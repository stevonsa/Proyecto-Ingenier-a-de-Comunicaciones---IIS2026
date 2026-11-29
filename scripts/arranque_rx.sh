#!/bin/bash
# Arranque del receptor en modo autonomo (lo ejecuta el servicio ie0527-rx).
# Carpeta del proyecto (la que contiene apps/ y scripts/)
DIR="$(cd "$(dirname "$0")/.." && pwd)"
# Reemplaza este script por el receptor: escucha permanente, LEDs y monitor HDMI.
# La potencia se puede cambiar con la variable POTENCIA (por defecto max).
exec "$HOME/venv/bin/python" "$DIR/apps/receptor.py" --referencias "$DIR/data/entrada" \
     --salida "$DIR/data/salida" --gpio --mostrar --potencia "${POTENCIA:-max}"
