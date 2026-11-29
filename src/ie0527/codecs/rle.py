"""RLE segun el anteproyecto: [intensidad:uint8, longitud:uint8]."""
import numpy as np
from ie0527.image_io import validate_image


def comprimir_sin_perdidas(imagen: np.ndarray) -> bytes:
    # Codifica la imagen como pares (intensidad, repeticiones), recorriéndola fila por fila
    validate_image(imagen)  # escala de grises de 8 bits y máximo 320x240
    pixels = imagen.tobytes(order="C")
    if not pixels:
        return b""
    encoded = bytearray()
    value, run = pixels[0], 1  # valor actual y cuántas veces seguidas aparece
    for pixel in pixels[1:]:
        # Mientras el píxel se repita se cuenta; una corrida se corta en 255 porque
        # la longitud ocupa un solo byte
        if pixel == value and run < 255:
            run += 1
        else:  # cambió el valor: se guarda el par y se empieza una corrida nueva
            encoded.extend((value, run))
            value, run = pixel, 1
    encoded.extend((value, run))  # guarda la última corrida
    return bytes(encoded)


def descomprimir_sin_perdidas(datos: bytes, ancho: int, alto: int) -> np.ndarray:
    # Reconstruye la imagen repitiendo cada intensidad la cantidad de veces indicada
    if not (1 <= ancho <= 320 and 1 <= alto <= 240):
        raise ValueError("Dimensiones invalidas")
    if len(datos) % 2:
        raise ValueError("Flujo RLE incompleto: cada par ocupa dos bytes")
    esperado = ancho * alto  # cantidad de píxeles que debe tener la imagen
    decoded = bytearray()
    for i in range(0, len(datos), 2):  # recorre los datos de dos en dos bytes
        value, run = datos[i], datos[i + 1]
        if run == 0:
            raise ValueError("RLE invalido: longitud de secuencia cero")
        if len(decoded) + run > esperado:
            raise ValueError("RLE supera el numero de pixeles esperado")
        decoded.extend(bytes([value]) * run)
    if len(decoded) != esperado:
        raise ValueError("RLE truncado: faltan pixeles")
    # Convierte la secuencia de píxeles de vuelta a una matriz de alto x ancho
    return np.frombuffer(decoded, dtype=np.uint8).reshape(alto, ancho).copy()
