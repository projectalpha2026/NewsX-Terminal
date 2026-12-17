FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NEWSX_DATA=/tmp/newsx
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY newsx ./newsx
RUN mkdir -p /tmp/newsx
EXPOSE 8080
CMD ["python", "-m", "newsx.server"]
