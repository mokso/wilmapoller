FROM python:3.14-slim

WORKDIR /usr/src/app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./

USER nobody
EXPOSE 8080
CMD [ "python", "-u", "./app.py" ]
