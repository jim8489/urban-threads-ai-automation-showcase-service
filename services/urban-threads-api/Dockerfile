FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml .
COPY config ./config
COPY commerce ./commerce
COPY manage.py .
RUN pip install --no-cache-dir .
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/staticfiles \
    && chown -R appuser:appuser /app/config /app/commerce /app/manage.py /app/staticfiles \
    && chmod -R u=rwX,go=rX /app/config /app/commerce \
    && chmod 644 /app/manage.py
USER appuser
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health/live', timeout=3)"
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:8001 --workers 2 --timeout 60 --access-logfile - --error-logfile -"]
