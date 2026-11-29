"""Codec DCT simplificado, NO es un archivo JPEG compatible.

Flujo determinista propio (metadatos externos en trama INICIO):
  cada bloque: delta DC (int16 big-endian), seguido de tokens AC
  [numero_de_ceros:uint8 (0..62), valor:int16] para AC no nulos,
  final de bloque: marcador 0xFF (no puede ser longitud de ceros).
La calidad Q (1..100) y dimensiones viajan en INICIO.
"""
import math
import struct

import numpy as np
from ie0527.image_io import validate_image

# Matriz base luminancia del JPEG (referencia; no interoperable con JPEG).
BASE = np.array([  # pasos de cuantización para Q = 50; Q los escala hacia arriba o abajo
    [16, 11, 10, 16, 24, 40, 51, 61],
    [12, 12, 14, 19, 26, 58, 60, 55],
    [14, 13, 16, 24, 40, 57, 69, 56],
    [14, 17, 22, 29, 51, 87, 80, 62],
    [18, 22, 37, 56, 68, 109, 103, 77],
    [24, 35, 55, 64, 81, 104, 113, 92],
    [49, 64, 78, 87, 103, 121, 120, 101],
    [72, 92, 95, 98, 112, 100, 103, 99],
], dtype=np.int32)


def _dct_matrix():
    # Matriz de la DCT de 8 puntos: con ella, C @ bloque @ C.T da los 64 coeficientes de frecuencia
    return np.array([
        [(math.sqrt(1 / 8) if u == 0 else math.sqrt(2 / 8))
         * math.cos((2 * x + 1) * u * math.pi / 16)
         for x in range(8)]
        for u in range(8)
    ], dtype=np.float64)


C = _dct_matrix()  # se calcula una sola vez al importar el módulo


def _zigzag():
    # Orden zigzag: recorre el bloque por diagonales, de las frecuencias bajas a las altas,
    # para que los ceros de las frecuencias altas queden juntos al final
    order = []
    for s in range(15):
        coords = [(r, s - r) for r in range(8) if 0 <= s - r < 8]
        if s % 2 == 0:
            coords.reverse()
        order.extend(coords)
    return order


ZIGZAG = _zigzag()  # lista de 64 posiciones (fila, columna)


def quant_table(q: int) -> np.ndarray:
    # Escala la tabla base según Q (1 a 100): Q alto = pasos pequeños = más calidad y menos compresión
    if type(q) is not int or not (1 <= q <= 100):
        raise ValueError("El factor de calidad Q debe ser entero de 1 a 100")
    scale = 5000 / q if q < 50 else 200 - 2 * q
    return np.clip(np.floor((BASE * scale + 50) / 100), 1, 255).astype(np.int32)


def _block_count(width: int, height: int) -> int:
    # Cantidad de bloques de 8x8 que cubren la imagen (redondeando hacia arriba)
    return math.ceil(width / 8) * math.ceil(height / 8)


def comprimir_con_perdidas(imagen: np.ndarray, nivel: int) -> bytes:
    # Comprime con pérdidas: DCT por bloques de 8x8, cuantización con Q, zigzag y RLE de ceros
    validate_image(imagen)
    table = quant_table(nivel)
    height, width = imagen.shape
    pad_h, pad_w = (-height) % 8, (-width) % 8
    # Completa la imagen hasta múltiplos de 8 repitiendo el borde
    padded = np.pad(imagen, ((0, pad_h), (0, pad_w)), mode="edge")
    previous_dc = 0
    data = bytearray()
    for row in range(0, padded.shape[0], 8):  # recorre los bloques de 8x8
        for col in range(0, padded.shape[1], 8):
            # Centra los valores en cero (-128 a 127) y aplica la DCT al bloque
            block = padded[row:row + 8, col:col + 8].astype(np.float64) - 128.0
            coefficients = C @ block @ C.T
            quantized = np.rint(coefficients / table).astype(np.int32)  # aquí se pierde información
            seq = [int(quantized[r, c]) for r, c in ZIGZAG]
            # El coeficiente DC (promedio del bloque) se guarda como diferencia con el bloque anterior
            dc = seq[0]
            delta_dc = dc - previous_dc
            if not (-32768 <= delta_dc <= 32767):
                raise ValueError("Delta DC fuera del rango int16")
            data.extend(struct.pack(">h", delta_dc))
            previous_dc = dc
            # Los 63 coeficientes AC se guardan como (ceros antes, valor) solo para los no nulos
            zeros = 0
            for value in seq[1:]:
                if value == 0:
                    zeros += 1
                else:
                    if not (-32768 <= value <= 32767):
                        raise ValueError("Coeficiente AC fuera del rango int16")
                    data.extend(struct.pack(">Bh", zeros, value))
                    zeros = 0
            data.append(255)  # Fin de bloque, ceros restantes implicitos.
    return bytes(data)


def descomprimir_con_perdidas(datos: bytes, ancho: int, alto: int, nivel: int) -> np.ndarray:
    # Hace el proceso inverso: lee los coeficientes, los multiplica por la tabla y aplica la DCT inversa
    if not (1 <= ancho <= 320 and 1 <= alto <= 240):
        raise ValueError("Dimensiones invalidas")
    table = quant_table(nivel)
    padded_h = math.ceil(alto / 8) * 8
    padded_w = math.ceil(ancho / 8) * 8
    output = np.zeros((padded_h, padded_w), dtype=np.uint8)
    previous_dc = 0
    pos = 0  # posición de lectura dentro de los datos
    for row in range(0, padded_h, 8):
        for col in range(0, padded_w, 8):
            if pos + 2 > len(datos):
                raise ValueError("DCT truncado: falta DC")
            (delta,) = struct.unpack_from(">h", datos, pos)
            pos += 2
            dc = previous_dc + delta
            previous_dc = dc
            seq = [dc] + [0] * 63  # por defecto todos los AC son cero
            idx = 1
            while True:
                if pos >= len(datos):
                    raise ValueError("DCT truncado: falta fin de bloque")
                run = datos[pos]
                pos += 1
                if run == 255:  # marcador de fin de bloque
                    break
                if run > 62 or idx + run >= 64 or pos + 2 > len(datos):
                    raise ValueError("Token AC mal formado")
                (value,) = struct.unpack_from(">h", datos, pos)
                pos += 2
                if value == 0:
                    raise ValueError("AC cero debe codificarse como longitud de ceros")
                idx += run
                seq[idx] = value
                idx += 1
            # Devuelve los coeficientes del orden zigzag a su posición en el bloque
            qblock = np.zeros((8, 8), dtype=np.float64)
            for (r, c), value in zip(ZIGZAG, seq):
                qblock[r, c] = value
            restored = C.T @ (qblock * table) @ C + 128.0  # DCT inversa y se quita el centrado
            output[row:row + 8, col:col + 8] = np.clip(np.rint(restored), 0, 255).astype(np.uint8)
    # Si sobran bytes, los datos no corresponden a esta imagen
    if pos != len(datos):
        raise ValueError("DCT contiene bytes sobrantes")
    return output[:alto, :ancho].copy()  # quita el relleno agregado para completar los bloques
