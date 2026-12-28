"""
Система управления документами юридической фирмы (курсовой проект).

Что умеет:
  - вход по логину/паролю, роли: admin / lawyer / assistant;
  - загрузка документов с категорией и уровнем конфиденциальности;
  - список с поиском и фильтрами, скачивание;
  - видимость строго конфиденциальных документов зависит от роли;
  - каждое скачивание и удаление пишется в журнал аудита.

Запуск вне Docker (для проверки логики):
  STORAGE_TYPE=local DATABASE_URL=sqlite:///local.db python app.py
В Docker все переменные задаёт docker-compose.yml.
"""
import io
import os
import time
import uuid

from flask import Flask, flash, redirect, render_template, request, send_file, session, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "postgresql://legaldoc:password@db:5432/legaldoc"
)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # предельный размер файла — 50 МБ

db = SQLAlchemy(app)

CATEGORIES = ["Договор", "Судебное дело", "Доверенность", "Консультация", "Внутренний документ"]
LEVELS = ["Общий", "Конфиденциальный", "Строго конфиденциально"]
STORAGE_TYPE = os.environ.get("STORAGE_TYPE", "minio")
LOCAL_DIR = os.environ.get("LOCAL_UPLOAD_DIR", "/app/uploads")
BUCKET = os.environ.get("MINIO_BUCKET", "legal-documents")


# ------------------------------------------------------------------ модели
class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # admin / lawyer / assistant

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Document(db.Model):
    __tablename__ = "documents"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    level = db.Column(db.String(40), nullable=False)
    filename = db.Column(db.String(255), nullable=False)        # имя файла у пользователя
    object_key = db.Column(db.String(255), nullable=False)      # ключ в хранилище
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    uploaded_at = db.Column(db.DateTime, server_default=db.func.now())
    owner = db.relationship("User", backref="documents")


class AuditLog(db.Model):
    __tablename__ = "audit_log"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    document_id = db.Column(db.Integer, nullable=True)
    action = db.Column(db.String(40), nullable=False)  # upload / download / delete / login
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    user = db.relationship("User", backref="audit_entries")


# ------------------------------------------------------------------ хранилище
def _minio_client():
    from minio import Minio
    return Minio(
        os.environ.get("MINIO_ENDPOINT", "storage:9000"),
        access_key=os.environ.get("MINIO_ACCESS_KEY", "minioadmin"),
        secret_key=os.environ.get("MINIO_SECRET_KEY", "minioadmin"),
        secure=False,
    )


def storage_put(object_key, data, filename):
    if STORAGE_TYPE == "minio":
        client = _minio_client()
        if not client.bucket_exists(BUCKET):
            client.make_bucket(BUCKET)
        client.put_object(BUCKET, object_key, io.BytesIO(data), len(data))
    else:  # локальный режим — только для локальной проверки без Docker
        os.makedirs(LOCAL_DIR, exist_ok=True)
        with open(os.path.join(LOCAL_DIR, object_key), "wb") as f:
            f.write(data)


def storage_get(object_key):
    if STORAGE_TYPE == "minio":
        resp = _minio_client().get_object(BUCKET, object_key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()
    with open(os.path.join(LOCAL_DIR, object_key), "rb") as f:
        return f.read()


def storage_delete(object_key):
    try:
        if STORAGE_TYPE == "minio":
            _minio_client().remove_object(BUCKET, object_key)
        else:
            path = os.path.join(LOCAL_DIR, object_key)
            if os.path.exists(path):
                os.remove(path)
    except Exception:
        pass  # метаданные в БД удаляем в любом случае, файл потом вычистит администратор


# ------------------------------------------------------------------ доступ
def current_user():
    uid = session.get("user_id")
    return db.session.get(User, uid) if uid else None


def can_see(doc, user):
    """Помощник не видит строго конфиденциальные документы коллег."""
    if user.role in ("admin", "lawyer"):
        return True
    return doc.owner_id == user.id or doc.level == "Общий"


def log_action(user, action, document_id=None):
    db.session.add(AuditLog(user_id=user.id, action=action, document_id=document_id))
    db.session.commit()


def seed_users():
    if User.query.first() is not None:
        return
    users = [
        User(username="admin", password_hash=generate_password_hash("admin123"), role="admin"),
        User(username="lawyer", password_hash=generate_password_hash("lawyer123"), role="lawyer"),
        User(username="assistant", password_hash=generate_password_hash("assistant123"), role="assistant"),
    ]
    db.session.add_all(users)
    db.session.commit()
    print("Созданы начальные пользователи: admin / lawyer / assistant")


# ------------------------------------------------------------------ страницы
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username", "")).first()
        if user and user.check_password(request.form.get("password", "")):
            session["user_id"] = user.id
            log_action(user, "login")
            return redirect(url_for("dashboard"))
        flash("Неверный логин или пароль")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def dashboard():
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    docs = [d for d in Document.query.all() if can_see(d, user)]
    stats = {cat: sum(1 for d in docs if d.category == cat) for cat in CATEGORIES}
    return render_template("dashboard.html", user=user, total=len(docs), stats=stats)


@app.route("/documents")
def documents():
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    q = request.args.get("q", "").strip().lower()
    cat = request.args.get("category", "")
    level = request.args.get("level", "")
    result = []
    for d in Document.query.order_by(Document.uploaded_at.desc()).all():
        if not can_see(d, user):
            continue
        if q and q not in d.title.lower() and q not in d.filename.lower():
            continue
        if cat and d.category != cat:
            continue
        if level and d.level != level:
            continue
        result.append(d)
    return render_template("documents.html", user=user, documents=result,
                           categories=CATEGORIES, levels=LEVELS)


@app.route("/upload", methods=["GET", "POST"])
def upload():
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    if request.method == "POST":
        f = request.files.get("file")
        if not f or f.filename == "":
            flash("Файл не выбран")
            return redirect(url_for("upload"))
        filename = secure_filename(f.filename)
        object_key = f"{uuid.uuid4()}_{filename}"
        storage_put(object_key, f.read(), filename)
        doc = Document(
            title=request.form.get("title") or filename,
            category=request.form.get("category", CATEGORIES[0]),
            level=request.form.get("level", LEVELS[0]),
            filename=filename,
            object_key=object_key,
            owner_id=user.id,
        )
        db.session.add(doc)
        db.session.commit()
        log_action(user, "upload", doc.id)
        flash("Документ загружен")
        return redirect(url_for("documents"))
    return render_template("upload.html", user=user, categories=CATEGORIES, levels=LEVELS)


@app.route("/download/<int:doc_id>")
def download(doc_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    doc = db.session.get(Document, doc_id)
    if doc is None or not can_see(doc, user):
        flash("Документ не найден или нет доступа")
        return redirect(url_for("documents"))
    data = storage_get(doc.object_key)
    log_action(user, "download", doc.id)
    return send_file(io.BytesIO(data), download_name=doc.filename, as_attachment=True)


@app.route("/delete/<int:doc_id>", methods=["POST"])
def delete(doc_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    doc = db.session.get(Document, doc_id)
    if doc is None:
        return redirect(url_for("documents"))
    if not (user.role == "admin" or doc.owner_id == user.id):
        flash("Удалять можно только свои документы (или быть администратором)")
        return redirect(url_for("documents"))
    storage_delete(doc.object_key)
    log_action(user, "delete", doc.id)
    db.session.delete(doc)
    db.session.commit()
    flash("Документ удалён")
    return redirect(url_for("documents"))


@app.route("/audit")
def audit():
    user = current_user()
    if not user:
        return redirect(url_for("login"))
    if user.role == "assistant":
        flash("Журнал аудита доступен юристам и администратору")
        return redirect(url_for("dashboard"))
    entries = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(100).all()
    return render_template("audit.html", user=user, entries=entries)


@app.route("/health")
def health():
    return {"status": "ok"}


def init_app():
    # в Docker MinIO может стартовать чуть позже приложения — пробуем несколько раз
    for attempt in range(5):
        try:
            with app.app_context():
                db.create_all()
                seed_users()
                if STORAGE_TYPE == "minio":
                    client = _minio_client()
                    if not client.bucket_exists(BUCKET):
                        client.make_bucket(BUCKET)
            break
        except Exception as exc:
            print(f"init attempt {attempt + 1}: {exc}")
            time.sleep(3)
    else:
        raise RuntimeError("Не удалось подключиться к базе/хранилищу")


if __name__ == "__main__":
    init_app()
    app.run(host="0.0.0.0", port=5000, debug=False)
