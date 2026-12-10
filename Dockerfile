FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scraper.py web.py server.py web_index.html ./
CMD ["python3", "server.py"]
