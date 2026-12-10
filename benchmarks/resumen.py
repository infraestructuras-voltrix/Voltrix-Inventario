import csv
import math
import statistics
import sys
from collections import defaultdict

ruta = sys.argv[1] if len(sys.argv) > 1 else "benchmarks/resultados.csv"
ms = defaultdict(list)
hashes = defaultdict(set)
with open(ruta, newline="") as f:
    for fila in csv.DictReader(f):
        n, w = int(fila["cambios"]), int(fila["workers"])
        ms[(n, w)].append(float(fila["ms"]))
        hashes[n].add((fila["hash_resultados"], fila["hash_estado"]))

tamanos = sorted({n for n, _ in ms})
workers = sorted({w for _, w in ms})


def num(x, dec=0):
    s = f"{x:,.{dec}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


med = {k: statistics.median(v) for k, v in ms.items()}
speedup = {}
for n in tamanos:
    for w in workers:
        if (n, w) in med and (n, 1) in med:
            speedup[(n, w)] = med[(n, 1)] / med[(n, w)]

print("| Cambios | " + " | ".join(str(w) for w in workers[:-1]) + f" | {workers[-1]} workers |")
print("|" + "---|" * (len(workers) + 1))
for n in tamanos:
    celdas = []
    for w in workers:
        if (n, w) not in med:
            celdas.append("-")
        elif w == 1:
            celdas.append(f"{num(med[(n, w)])} ms")
        else:
            celdas.append(f"{num(med[(n, w)])} ms ({num(speedup[(n, w)], 2)}×)")
    print(f"| {num(n)} | " + " | ".join(celdas) + " |")

print()
print("Corridas por celda: " + ", ".join(
    f"{num(n)} cambios: " + "/".join(str(len(ms.get((n, w), []))) for w in workers) for n in tamanos))
print("Hashes iguales: " + ", ".join(
    f"{num(n)} {'✓' if len(hashes[n]) == 1 else '✗'}" for n in tamanos))

print()
print("Líneas: " + ", ".join(num(n) for n in tamanos) + " cambios")
tope = max(math.ceil(max(speedup.values())), 2)
print("```mermaid")
print("xychart-beta")
print('  title "Speedup Tsec / Tpar"')
print(f'  x-axis "workers" [{", ".join(str(w) for w in workers)}]')
print(f'  y-axis "speedup" 0 --> {tope}')
for n in tamanos:
    print("  line [" + ", ".join(f"{speedup.get((n, w), 0):.2f}" for w in workers) + "]")
print("```")
