"""Metricas de imagen y de transferencia (contabilizacion de capa aplicacion)."""
import math
import numpy as np


def mse(original: np.ndarray, reconstruida: np.ndarray) -> float:
    # Error cuadrático medio entre la imagen original y la reconstruida (sección 9.7)
    if original.shape != reconstruida.shape:
        raise ValueError("Las imagenes tienen dimensiones distintas")
    if original.dtype != np.uint8 or reconstruida.dtype != np.uint8:
        raise ValueError("Las imagenes deben tener pixeles uint8")
    # Se pasa a float para que la resta no se desborde con números de 8 bits
    delta = original.astype(np.float64) - reconstruida.astype(np.float64)
    return float(np.mean(delta ** 2))


def psnr(original: np.ndarray, reconstruida: np.ndarray) -> float:
    # PSNR en dB: 10·log10(255² / MSE). Si las imágenes son idénticas (MSE = 0) es infinito
    error = mse(original, reconstruida)
    return math.inf if error == 0.0 else 10 * math.log10((255.0 ** 2) / error)


def razon_compresion(tamano_original: int, tamano_destino: int) -> float:
    # Cuántas veces más pequeño es el destino que el original (2,0 = la mitad)
    if tamano_destino <= 0:
        raise ValueError("El tamano destino debe ser positivo")
    return tamano_original / tamano_destino


def overhead_pct(tamano_enviado: int, carga_util: int) -> float:
    # Porcentaje de lo enviado que no es imagen: encabezados, tramas de control y reenvíos
    if tamano_enviado <= 0 or not (0 <= carga_util <= tamano_enviado):
        raise ValueError("Conteos de bytes invalidos")
    return 100 * (tamano_enviado - carga_util) / tamano_enviado


def bit_errors(a: bytes, b: bytes) -> int:
    # Cuenta los bits distintos entre dos secuencias de bytes (base para calcular la BER)
    if len(a) != len(b):
        raise ValueError("Para calcular BER los flujos deben tener igual longitud")
    # El XOR deja en 1 los bits que difieren y bit_count() los cuenta
    return sum((x ^ y).bit_count() for x, y in zip(a, b))
