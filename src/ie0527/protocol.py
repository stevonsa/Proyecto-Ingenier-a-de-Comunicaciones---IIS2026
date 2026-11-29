"""Protocolo de aplicacion basado en la seccion 7.6 del anteproyecto.

Tramas nRF24: 32 bytes maximo. Encabezado 2 bytes: [tipo 2 bits | seq 14 bits].
INICIO: 32 bytes exactos, DATOS: 2 + hasta 30, FIN: 9,
RESPUESTA: 4 + hasta 14 secuencias de 2 bytes.
No sustituye ACK/CRC16 fisicos que administra el chip de radio.
"""
from dataclasses import dataclass, field
import math
import struct
import zlib

# Límites del protocolo
MAX_FRAME = 32  # carga útil máxima del nRF24L01
DATA_SIZE = 30  # bytes de imagen por trama DATOS (32 - 2 de encabezado)
MAX_SEQ = 0x3FFF  # el número de secuencia usa 14 bits (máximo 16383 tramas)
START, DATA, END, REPLY = range(4)  # tipos de trama (2 bits del encabezado)
OK, MISSING, CRC_ERROR, DECODE_ERROR = range(4)  # estados que puede traer una RESPUESTA
# Formato binario de cada trama (big-endian): H = 2 bytes, B = 1 byte, I = 4 bytes
START_STRUCT = struct.Struct(">HBBBHHBIIHIII")
END_STRUCT = struct.Struct(">HBIH")
REPLY_STRUCT = struct.Struct(">HBB")
assert START_STRUCT.size == 32  # INICIO debe ocupar exactamente una trama completa


def crc32(data: bytes) -> int:
    # Calcula el CRC32 de los datos como entero sin signo (verificación de extremo a extremo)
    return zlib.crc32(data) & 0xFFFFFFFF


def _header(kind: int, seq: int = 0) -> int:
    # Arma el encabezado de 2 bytes: 2 bits de tipo seguidos de 14 bits de secuencia
    if kind not in (START, DATA, END, REPLY) or not (0 <= seq <= MAX_SEQ):
        raise ValueError("Tipo o secuencia incorrecta")
    return (kind << 14) | seq


def frame_type(frame: bytes) -> int:
    # Devuelve el tipo de trama leyendo los 2 bits más altos del encabezado
    if len(frame) < 2 or len(frame) > MAX_FRAME:
        raise ValueError("Trama invalida")
    return struct.unpack_from(">H", frame)[0] >> 14


def frame_seq(frame: bytes) -> int:
    # Devuelve el número de secuencia leyendo los 14 bits más bajos del encabezado
    if len(frame) < 2:
        raise ValueError("Trama incompleta")
    return struct.unpack_from(">H", frame)[0] & MAX_SEQ


@dataclass(frozen=True)
class StartFrame:  # Crea el objeto con los metadatos que viajan en la trama INICIO
    session: int
    group: int
    mode: str  # "rle" o "dct"
    quality: int
    width: int
    height: int
    compressed_length: int
    original_length: int
    total_frames: int
    crc_compressed: int
    crc_original: int
    pre_start_ms: int = 0

    def pack(self) -> bytes:
        # Valida los metadatos y los convierte en los 32 bytes de la trama INICIO
        if not (0 <= self.session <= 255 and 0 <= self.group <= 255):
            raise ValueError("Session/grupo fuera de rango")
        if not (1 <= self.width <= 320 and 1 <= self.height <= 240):
            raise ValueError("Dimensiones invalidas")
        if self.original_length != self.width * self.height:
            raise ValueError("Tamaño original invalido")
        if self.compressed_length <= 0 or self.total_frames != math.ceil(self.compressed_length / DATA_SIZE):
            raise ValueError("Tamaño comprimido o numero de tramas invalido")
        if not (1 <= self.total_frames <= MAX_SEQ):
            raise ValueError("Demasiadas tramas")
        # Un solo byte guarda el modo y la calidad: bit alto en 1 = DCT, los otros 7 bits = Q
        if self.mode == "rle" and self.quality == 0:
            mode_byte = 0
        elif self.mode == "dct" and 1 <= self.quality <= 100:
            mode_byte = 0x80 | self.quality
        else:
            raise ValueError("Modo/calidad invalidos")
        return START_STRUCT.pack(
            _header(START), self.session, self.group, mode_byte,
            self.width, self.height, 8, self.compressed_length,  # 8 = bits por píxel
            self.original_length, self.total_frames, self.crc_compressed,
            self.crc_original, self.pre_start_ms,
        )

    @classmethod
    def unpack(cls, frame: bytes) -> "StartFrame":
        # Lee una trama INICIO recibida y reconstruye el objeto con sus metadatos
        if len(frame) != START_STRUCT.size:
            raise ValueError("INICIO debe ocupar 32 bytes")
        (head, session, group, mode_byte, width, height, depth,
         compressed_len, original_len, count, cc, co, wait_ms) = START_STRUCT.unpack(frame)
        if head != _header(START) or depth != 8:
            raise ValueError("Trama INICIO mal formada")
        # Separa el modo (bit alto) de la calidad Q (7 bits bajos)
        mode = "dct" if mode_byte & 0x80 else "rle"
        q = mode_byte & 0x7F
        result = cls(session, group, mode, q, width, height, compressed_len,
                     original_len, count, cc, co, wait_ms)
        result.pack()  # Reutiliza validaciones de contenido.
        return result


def split_data(data: bytes) -> list[bytes]:
    # Divide los datos comprimidos en tramas DATOS de 30 bytes, numeradas desde 1
    if not data:
        raise ValueError("No hay datos comprimidos")
    count = math.ceil(len(data) / DATA_SIZE)
    if count > MAX_SEQ:
        raise ValueError("El contador de 14 bits no alcanza")
    return [struct.pack(">H", _header(DATA, i + 1)) + data[i * DATA_SIZE:(i + 1) * DATA_SIZE]
            for i in range(count)]


def pack_end(session: int, compressed_crc: int, retry_count: int = 0) -> bytes:
    # Arma la trama FIN: sesión, CRC32 de los datos comprimidos y retransmisiones del TX
    return END_STRUCT.pack(_header(END), session, compressed_crc, retry_count)


def unpack_end(frame: bytes) -> tuple[int, int, int]:
    # Lee una trama FIN y devuelve (sesión, CRC32, retransmisiones)
    if len(frame) != END_STRUCT.size:
        raise ValueError("Longitud FIN invalida")
    head, session, crc_value, retries = END_STRUCT.unpack(frame)
    if head != _header(END):
        raise ValueError("Tipo de trama invalido")
    return session, crc_value, retries


def pack_reply(session: int, status: int, missing: list[int] | None = None) -> bytes:
    # Arma la trama RESPUESTA: estado y hasta 14 secuencias faltantes (2 bytes cada una)
    missing = missing or []
    if len(missing) > 14 or status not in (OK, MISSING, CRC_ERROR, DECODE_ERROR):
        raise ValueError("RESPUESTA invalida")
    if not all(1 <= seq <= MAX_SEQ for seq in missing):
        raise ValueError("Numero de secuencia invalido")
    return REPLY_STRUCT.pack(_header(REPLY), session, status) + b"".join(
        struct.pack(">H", seq) for seq in missing)


def unpack_reply(frame: bytes) -> tuple[int, int, list[int]]:
    # Lee una trama RESPUESTA y devuelve (sesión, estado, lista de faltantes)
    if len(frame) < 4 or len(frame) > 32 or (len(frame) - 4) % 2:
        raise ValueError("Longitud RESPUESTA invalida")
    header, session, status = REPLY_STRUCT.unpack_from(frame)
    if header != _header(REPLY) or status not in (OK, MISSING, CRC_ERROR, DECODE_ERROR):
        raise ValueError("RESPUESTA mal formada")
    missing = [struct.unpack_from(">H", frame, pos)[0] for pos in range(4, len(frame), 2)]
    if not all(1 <= seq <= MAX_SEQ for seq in missing):
        raise ValueError("Secuencias faltantes invalidas")
    return session, status, missing


@dataclass
class Reassembler:  # Crea el objeto que guarda las tramas DATOS y reconstruye los datos comprimidos
    meta: StartFrame
    packets: dict[int, bytes] = field(default_factory=dict)  # secuencia -> 30 bytes de datos

    def add(self, frame: bytes) -> None:
        # Guarda una trama DATOS en su posición, después de validar tipo, secuencia y tamaño
        if frame_type(frame) != DATA or len(frame) < 3:
            raise ValueError("Se esperaba una trama DATOS")
        seq = frame_seq(frame)
        if not (1 <= seq <= self.meta.total_frames):
            raise ValueError("Secuencia DATOS fuera de rango")
        payload = frame[2:]
        # Todas las tramas llevan 30 bytes salvo la última, que lleva lo que sobra
        expected_len = DATA_SIZE if seq < self.meta.total_frames else (
            self.meta.compressed_length - DATA_SIZE * (self.meta.total_frames - 1))
        if len(payload) != expected_len:
            raise ValueError("Longitud de fragmento invalida")
        # Un duplicado idéntico se acepta (ACK perdido); uno con datos distintos es un error
        if seq in self.packets and self.packets[seq] != payload:
            raise ValueError("Duplicado contradictorio")
        self.packets[seq] = payload

    def missing(self) -> list[int]:
        # Lista los números de secuencia que todavía no han llegado
        return [seq for seq in range(1, self.meta.total_frames + 1)
                if seq not in self.packets]

    def reconstruct(self) -> bytes:
        # Une los fragmentos en orden y verifica el tamaño y el CRC32 con los de INICIO
        if self.missing():
            raise ValueError("Faltan fragmentos")
        result = b"".join(self.packets[seq] for seq in range(1, self.meta.total_frames + 1))
        if len(result) != self.meta.compressed_length or crc32(result) != self.meta.crc_compressed:
            raise ValueError("CRC32 de datos comprimidos incorrecto")
        return result
