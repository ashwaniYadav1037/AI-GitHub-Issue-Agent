FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 agent && mkdir /app/data && chown agent:agent /app/data
COPY --chown=agent:agent . .
USER agent
EXPOSE 8000
CMD ["gunicorn","--preload","-w","2","--threads","4","-t","120","-b","0.0.0.0:8000","wsgi:app"]
