"""Par de radios en memoria para probar el control de enlace sin hardware.

Modela lo que el control de enlace ve del nRF24 despues de sus reintentos:
  - perdida:     la trama no llega aunque el chip reintente (send -> False)
  - perdida_ack: la trama llega pero el ACK se pierde (send -> False y el
                 receptor la tiene: provoca duplicados)
Los tiempos no son reales; solo sirve para validar la logica.
"""
import queue
import random
import threading
from typing import Optional


class CanalSimulado:  # Crea un canal falso con dos radios (tx y rx) conectados por colas en memoria
    def __init__(self, perdida: float = 0.0, perdida_ack: float = 0.0, semilla: int = 0):
        if not (0 <= perdida < 1 and 0 <= perdida_ack < 1):
            raise ValueError("Probabilidades fuera de rango")
        self.perdida = perdida
        self.perdida_ack = perdida_ack
        self._rng = random.Random(semilla)  # con la misma semilla las pérdidas se repiten igual
        self._lock = threading.Lock()  # el TX y el RX corren en hilos distintos
        self._colas = (queue.Queue(), queue.Queue())  # una cola de llegada por cada radio
        self.activo = [True, True]  # poner un lado en False simula un radio apagado
        self.tx = RadioSimulada(self, 0)
        self.rx = RadioSimulada(self, 1)

    def _transmitir(self, origen: int, frame: bytes) -> bool:
        # Entrega la trama al otro lado según las probabilidades de pérdida
        destino = 1 - origen
        if not self.activo[destino]:
            return False  # nadie está escuchando
        with self._lock:
            se_pierde = self._rng.random() < self.perdida
            sin_ack = self._rng.random() < self.perdida_ack
        if se_pierde:
            return False  # la trama no llega
        self._colas[destino].put(bytes(frame))
        return not sin_ack  # llegó, pero si se perdió el ACK el TX cree que falló


class RadioSimulada:  # Crea un radio falso con los mismos métodos que Nrf24Radio
    def __init__(self, canal: CanalSimulado, lado: int):
        self._canal = canal
        self._lado = lado
        self.reintentos_hw = 0
        self.tramas_fallidas_hw = 0

    def send(self, frame: bytes) -> bool:
        if not 1 <= len(frame) <= 32:
            raise ValueError("La trama debe tener de 1 a 32 bytes")
        ok = self._canal._transmitir(self._lado, frame)
        if not ok:  # simula que el chip agotó sus 15 reintentos
            self.reintentos_hw += 15
            self.tramas_fallidas_hw += 1
        return ok

    def receive(self, timeout_s: Optional[float] = None) -> Optional[bytes]:
        # Saca la siguiente trama de la cola; None si no llega nada a tiempo
        try:
            return self._canal._colas[self._lado].get(timeout=timeout_s)
        except queue.Empty:
            return None

    def vaciar(self) -> None:
        # Descarta todas las tramas que estén esperando en la cola
        cola = self._canal._colas[self._lado]
        while True:
            try:
                cola.get_nowait()
            except queue.Empty:
                return

    def canal_ocupado(self) -> bool:
        return False  # en la simulación el canal siempre está libre
