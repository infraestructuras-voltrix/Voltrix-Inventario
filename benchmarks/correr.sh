#!/usr/bin/env bash
# Benchmark de lotes contra PostgreSQL en Docker (T-INV-05).
# Uso: benchmarks/correr.sh [rapido]
set -euo pipefail
cd "$(dirname "$0")/.."

modo="${1:-completo}"
case "$modo" in
completo)
	patron='Postgres'
	cuenta=5
	limite=120m
	sufijo=''
	;;
rapido)
	patron='Postgres/cambios=(1000|10000)/'
	cuenta=1
	limite=30m
	sufijo='-rapido'
	;;
*)
	echo "Uso: benchmarks/correr.sh [rapido]" >&2
	exit 2
	;;
esac
csv="$PWD/benchmarks/resultados$sufijo.csv"

for cmd in docker go python3; do
	command -v "$cmd" >/dev/null || { echo "Error: falta '$cmd' en el PATH" >&2; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Error: Docker no responde (¿está corriendo el servicio?)" >&2; exit 1; }

limpiar() { docker rm -f bench-pg >/dev/null 2>&1 || true; }
trap limpiar EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

limpiar
echo "==> Levantando PostgreSQL"
docker run -d --rm --name bench-pg -e POSTGRES_PASSWORD=bench -e POSTGRES_USER=bench \
	-e POSTGRES_DB=bench postgres:16-alpine -c max_connections=60 >/dev/null

listo=0
for _ in $(seq 60); do
	if docker exec bench-pg pg_isready -h 127.0.0.1 -U bench -d bench >/dev/null 2>&1 &&
		docker exec bench-pg psql -h 127.0.0.1 -U bench -d bench -c 'select 1' >/dev/null 2>&1; then
		listo=1
		break
	fi
	sleep 1
done
[ "$listo" = 1 ] || { echo "Error: PostgreSQL no arrancó en 60 s" >&2; exit 1; }

ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' bench-pg)
[ -n "$ip" ] || { echo "Error: no se obtuvo la IP del contenedor" >&2; exit 1; }

echo "==> Guardando datos del equipo en benchmarks/maquina.txt"
{
	echo "CPU: $(LC_ALL=C lscpu | awk -F: '/^Model name/ {gsub(/^ +/, "", $2); print $2}')"
	echo "Núcleos: $(LC_ALL=C lscpu | awk -F: '/^Core\(s\) per socket/ {c=$2} /^Socket\(s\)/ {s=$2} END {print c*s}')"
	echo "Hilos: $(nproc)"
	echo "RAM: $(LC_ALL=C free -h | awk '/^Mem:/ {print $2}')"
	echo "SO: $(. /etc/os-release && echo "$PRETTY_NAME")"
	echo "Kernel: $(uname -r)"
	echo "Go: $(go version)"
	echo "PostgreSQL: $(docker exec bench-pg psql -U bench -d bench -tAc 'select version()')"
	echo "Fecha: $(date '+%Y-%m-%d %H:%M')"
} >benchmarks/maquina.txt

rm -f "$csv"
echo "==> Corriendo benchmark ($modo, count=$cuenta)"
INVENTARIO_TEST_DSN="postgres://bench:bench@$ip:5432/bench?sslmode=disable" \
	INVENTARIO_BENCH_CSV="$csv" \
	go test -run '^$' -bench "$patron" -benchtime 1x -count "$cuenta" -timeout "$limite" ./app/ |
	tee "benchmarks/salida$sufijo.txt" ||
	{ echo "Error: el benchmark falló (ver benchmarks/salida$sufijo.txt)" >&2; exit 1; }

echo "==> Resumen"
python3 benchmarks/resumen.py "$csv"
