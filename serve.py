"""Levanta el servicio de predicciones en http://127.0.0.1:8000.

Solo escucha en 127.0.0.1: lo usa el backend en la misma máquina, nunca el
navegador. El host y el puerto están fijos aquí a propósito.

Uso:  python serve.py
"""
import logging

import uvicorn

HOST = "127.0.0.1"
PORT = 8000

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run("analisis_model.service:app", host=HOST, port=PORT, workers=1)
