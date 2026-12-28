# --- базовый образ: slim-версия экономит место и уменьшает поверхность атаки ---
FROM python:3.12-slim

# не пишем .pyc и не буферизуем вывод — логи сразу попадают в docker logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# отдельный непривилегированный пользователь: приложение в контейнере
# не должно работать от root
RUN useradd --create-home --uid 10001 appuser

# сначала только зависимости — слой закэшируется, пока не изменится requirements.txt
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY templates/ ./templates/
COPY static/ ./static/
RUN mkdir -p /app/uploads && chown -R appuser:appuser /app

USER appuser

EXPOSE 5000

# gunicorn вместо встроенного dev-сервера Flask
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "120", "app:app"]
