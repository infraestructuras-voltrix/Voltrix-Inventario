# Benchmark preliminar del núcleo de lotes (T-INV-05)

Mide `workers.Procesar` directamente, sin HTTP, con 1 worker (línea base secuencial, bucle sin
goroutines) y con 2, 4, 8 y 16 workers. Speedup = `Tsec / Tpar`, con la mediana de 5 corridas.

## Equipo

| | |
|---|---|
| CPU | Intel Core i5-12450H (8 núcleos, 12 hilos) |
| RAM | 16 GB |
| SO | Arch Linux, kernel 7.3.6 |
| Go | 1.27.4 |
| PostgreSQL | 16.16 (`postgres:16-alpine` en Docker, `max_connections=60`) |

## 1. Demora simulada (sin base de datos)

Cada cambio espera una demora fija (`time.Sleep(100µs)`, que en la práctica es ~1 ms) en lugar de
ir a PostgreSQL. Mide solo el reparto entre workers.

```bash
go test -run '^$' -bench . -benchtime 1x -count 5 ./app/business/workers
```

| Cambios | 1 | 2 | 4 | 8 | 16 workers |
|---|---|---|---|---|---|
| 1.000 | 1065 ms | 535 ms (1,99×) | 270 ms (3,95×) | 158 ms (6,73×) | 107 ms (9,98×) |
| 10.000 | 10662 ms | 5351 ms (1,99×) | 2698 ms (3,95×) | 1567 ms (6,81×) | 1087 ms (9,81×) |

## 2. PostgreSQL real

Catálogo sintético de 10.000 activos en un esquema aparte, pool de conexiones = workers. Cada
corrida aplica `AplicarCambio` (transacción corta con `SELECT … FOR UPDATE`) a todos los cambios
con una marca más nueva, así que todos escriben (resultado `actualizado`). Antes de cada caso se
hace `VACUUM ANALYZE` para que todos partan de la misma tabla.

```bash
docker run -d --rm --name bench-pg -e POSTGRES_PASSWORD=bench -e POSTGRES_USER=bench \
  -e POSTGRES_DB=bench postgres:16-alpine -c max_connections=60
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' bench-pg)
INVENTARIO_TEST_DSN="postgres://bench:bench@$IP:5432/bench?sslmode=disable" \
  go test -run '^$' -bench Postgres -benchtime 1x -count 5 -timeout 90m ./app/
```

Se usa la IP del contenedor y no un puerto publicado: con 16 workers el proxy de Docker cortaba
conexiones.

| Cambios | 1 | 2 | 4 | 8 | 16 workers |
|---|---|---|---|---|---|
| 1.000 | 1266 ms | 925 ms (1,37×) | 499 ms (2,54×) | 307 ms (4,13×) | 243 ms (5,21×) |
| 10.000 | 13560 ms | 9394 ms (1,44×) | 5300 ms (2,56×) | 3315 ms (4,09×) | 2542 ms (5,33×) |

## Lectura

- Con la demora simulada el speedup es casi lineal hasta 4 workers y luego crece menos: los
  workers pasan casi todo el tiempo esperando, y el reparto por `hash(id) mod N` no queda
  perfectamente parejo (el worker con más cambios marca el final del lote).
- Con PostgreSQL el speedup es menor (5,3× con 16): cada cambio es un `COMMIT` que espera la
  escritura del WAL en disco, y la base comparte los mismos núcleos que el benchmark. Más
  workers dejan de ayudar cuando el disco y la CPU de PostgreSQL se saturan; además el pool de
  conexiones limita los workers útiles (`WORKERS <= DB_MAX_CONEXIONES`).
- Con 2 workers la ganancia es baja (1,4×) porque el costo fijo de cada transacción domina.
- En la EC2 (`DB_MAX_CONEXIONES=4`, `max_connections=10`) el techo práctico es 4 workers (~2,5×).
