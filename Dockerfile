FROM python:3.13-slim
WORKDIR /service
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home analyst && mkdir .cache && chown analyst .cache
COPY app/ app/
USER analyst
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "from urllib.request import urlopen; urlopen('http://localhost:8000/health',timeout=3)"
CMD ["uvicorn","app.api:app","--host","0.0.0.0","--port","8000"]
