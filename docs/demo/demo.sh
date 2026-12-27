#!/bin/bash
# Sesión que graba docs/demo/auditkit.gif. Arma en un temporal un repo cuyo
# README miente y lo audita como lo haría un paso de CI. Para regenerar el GIF:
#   script -q -e --log-out out.log --log-timing timing.log \
#     -c "stty cols 92 rows 34; docs/demo/demo.sh"
#   python docs/demo/render_gif.py out.log timing.log docs/demo/auditkit.gif 92 34
# (render_gif.py usa pyte y Pillow: pip install -e ".[demo]")
set -u
dir=$(mktemp -d)
mkdir -p "$dir/saludos/saludos"
printf 'def saludar(nombre):\n    return f"Hola, {nombre}"\n' > "$dir/saludos/saludos/__init__.py"
cat > "$dir/saludos/README.md" <<'MD'
# saludos

Librería de saludos con 100% coverage.

```python
from saludos import saludar, despedir

saludar("Ana")
despedir("Ana")
```
MD
cd "$dir"
escribir() { printf '\033[1;32m$\033[0m '; for ((i=0;i<${#1};i++)); do printf '%s' "${1:i:1}"; sleep 0.03; done; echo; sleep 0.4; }
escribir "cat saludos/README.md"
cat saludos/README.md
sleep 1.5
escribir "auditor saludos --fail-on no-sostenible"
python -m auditor saludos --fail-on no-sostenible < /dev/null
code=$?
sleep 0.5
escribir 'echo $?'
echo $code
sleep 3
rm -rf "$dir"
