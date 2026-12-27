"""Convierte una grabación de `script` (log + timing) en un GIF.

Uso: python render_gif.py out.log timing.log salida.gif COLUMNAS FILAS
Necesita pyte y Pillow. Ver demo.sh para grabar la sesión.
"""

import sys
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

_FUENTE = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
_NEGRITA = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
_ANCHO, _ALTO, _MARGEN = 9, 19, 14
_FONDO = (30, 31, 28)
_COLOR = {
    "default": (220, 220, 210),
    "black": (40, 40, 40),
    "red": (240, 90, 90),
    "green": (120, 210, 110),
    "yellow": (230, 200, 90),
    "blue": (110, 160, 240),
    "magenta": (210, 130, 220),
    "cyan": (100, 200, 220),
    "white": (235, 235, 235),
}
# DejaVu no trae emoji: se dibujan con un símbolo del mismo significado.
_EMOJI = {
    "✅": ("✔", _COLOR["green"]),
    "❌": ("✘", _COLOR["red"]),
    "🔄": ("↻", _COLOR["yellow"]),
}


def _eventos(log: Path, timing: Path) -> list[tuple[float, bytes]]:
    datos = log.read_bytes()
    datos = datos[datos.index(b"\n") + 1 :]  # la cabecera "Script started..."
    eventos = []
    pos = 0
    for linea in timing.read_text().splitlines():
        demora, largo = linea.split()
        trozo = datos[pos : pos + int(largo)]
        # rich cuenta "⏸️" como 2 columnas y pyte como 1; sin esto la tabla se corre.
        eventos.append((float(demora), trozo.replace("⏸️".encode(), "‖ ".encode())))
        pos += int(largo)
    return eventos


def _cuadro(pantalla: pyte.Screen, fuente, negrita) -> Image.Image:
    img = Image.new(
        "RGB",
        (pantalla.columns * _ANCHO + 2 * _MARGEN, pantalla.lines * _ALTO + 2 * _MARGEN),
        _FONDO,
    )
    dibujo = ImageDraw.Draw(img)
    for y in range(pantalla.lines):
        fila = pantalla.buffer[y]
        for x in range(pantalla.columns):
            celda = fila[x]
            if celda.data in (" ", ""):
                continue
            texto, color = _EMOJI.get(
                celda.data, (celda.data, _COLOR.get(celda.fg, _COLOR["default"]))
            )
            dibujo.text(
                (_MARGEN + x * _ANCHO, _MARGEN + y * _ALTO),
                texto,
                font=negrita if celda.bold else fuente,
                fill=color,
            )
    return img


def main(log: str, timing: str, salida: str, columnas: str, filas: str) -> None:
    pantalla = pyte.Screen(int(columnas), int(filas))
    flujo = pyte.ByteStream(pantalla)
    fuente = ImageFont.truetype(_FUENTE, 15)
    negrita = ImageFont.truetype(_NEGRITA, 15)

    cuadros: list[Image.Image] = []
    duraciones: list[int] = []
    acumulado = 0.0
    for demora, trozo in _eventos(Path(log), Path(timing)):
        acumulado += demora
        if acumulado >= 0.05:
            if cuadros:
                duraciones.append(int(acumulado * 1000))
            cuadros.append(_cuadro(pantalla, fuente, negrita))
            acumulado = 0.0
        flujo.feed(trozo)
    if cuadros:
        duraciones.append(int(acumulado * 1000) or 50)
    cuadros.append(_cuadro(pantalla, fuente, negrita))
    duraciones.append(4000)  # el resultado queda a la vista antes de repetir
    cuadros[0].save(
        salida, save_all=True, append_images=cuadros[1:], duration=duraciones, loop=0
    )


if __name__ == "__main__":
    main(*sys.argv[1:6])
