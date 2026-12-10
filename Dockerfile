FROM apify/actor-python:3.12

# Lightweight, Tesseract-free image optimized for 512MB RAM & fast Standby cold starts
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /usr/src/app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./

RUN python3 -m compileall -q src/

CMD ["python3", "-m", "src"]
