# Benchmark del núcleo de lotes (T-INV-05)

Mide `workers.Procesar` directamente, sin HTTP, con 1 worker (línea base secuencial, bucle sin
goroutines) y con 2, 4, 8 y 16 workers. Speedup = `Tsec / Tpar`, con la mediana de 5 corridas.
El límite de 100 cambios es del endpoint; aquí los lotes llegan a 50.000.

## Cómo correrlo

```bash
benchmarks/correr.sh          # matriz completa, 5 corridas por celda (~45 min)
benchmarks/correr.sh rapido   # 1.000 y 10.000 cambios, 1 corrida por celda (~1,5 min)
```

El script levanta `postgres:16-alpine` en Docker (`max_connections=60`), espera a que acepte
conexiones, guarda los datos del equipo en [maquina.txt](maquina.txt), corre
`go test -bench Postgres -benchtime 1x -count 5 ./app/`, borra el contenedor (también con Ctrl+C)
e imprime la tabla y la gráfica con [resumen.py](resumen.py). Se conecta por la IP del contenedor
y no por un puerto publicado: con 16 workers el proxy de Docker cortaba conexiones.

Salidas: [resultados.csv](resultados.csv) (una fila por corrida: cambios, workers, ms y las dos
huellas) y [salida.txt](salida.txt) (salida cruda de `go test`).

## Equipo

| | |
|---|---|
| CPU | Intel Core i5-12450H (8 núcleos, 12 hilos) |
| RAM | 16 GB |
| SO | Arch Linux, kernel 7.3.6 |
| Go | 1.27.4 |
| PostgreSQL | 16.16 (`postgres:16-alpine` en Docker, en el mismo equipo) |

## Método

- Catálogo sintético de 50.000 activos en un esquema aparte del de la API, copiado a una tabla
  plantilla. Antes de cada corrida se restaura el mismo catálogo
  (`TRUNCATE` + `INSERT … SELECT` desde la plantilla + `ANALYZE`), fuera del tiempo medido.
- El lote es fijo por tamaño: los activos `1..n` pasan a `en_mantenimiento` con una marca más
  nueva, así que todos los cambios escriben (`actualizado`).
- Pool de conexiones = workers. Cada cambio es una transacción corta con `SELECT … FOR UPDATE`
  (`AplicarCambio`), igual que en la API.
- Una corrida de calentamiento sin medir por celda y luego 5 medidas; se reporta la mediana.
- Prueba de igualdad: en cada corrida se calcula el sha256 de los resultados y del estado final
  de la tabla (`ORDER BY id`). Si alguna corrida del mismo tamaño difiere, el benchmark falla.
  En las 75 corridas las huellas fueron iguales por tamaño (ver el CSV).

## 1. PostgreSQL real

| Cambios | 1 | 2 | 4 | 8 | 16 workers |
|---|---|---|---|---|---|
| 1.000 | 1.415 ms | 927 ms (1,53×) | 503 ms (2,82×) | 394 ms (3,59×) | 265 ms (5,35×) |
| 10.000 | 14.668 ms | 8.832 ms (1,66×) | 5.368 ms (2,73×) | 3.107 ms (4,72×) | 2.471 ms (5,94×) |
| 50.000 | 71.454 ms | 55.579 ms (1,29×) | 25.771 ms (2,77×) | 16.179 ms (4,42×) | 12.993 ms (5,50×) |

Speedup por número de workers (líneas: 1.000, 10.000 y 50.000 cambios):

```mermaid
xychart-beta
  title "Speedup Tsec / Tpar"
  x-axis "workers" [1, 2, 4, 8, 16]
  y-axis "speedup" 0 --> 6
  line [1.00, 1.53, 2.82, 3.59, 5.35]
  line [1.00, 1.66, 2.73, 4.72, 5.94]
  line [1.00, 1.29, 2.77, 4.42, 5.50]
```

Con 4 o más workers el speedup es mayor que 1 en todos los tamaños (entre 2,7× y 5,9×).

## 2. Demora simulada (sin base de datos)

Cada cambio espera una demora fija (`time.Sleep(100µs)`, que en la práctica es ~1 ms) en lugar de
ir a PostgreSQL. Mide solo el reparto entre workers.

```bash
go test -run '^$' -bench . -benchtime 1x -count 5 ./app/business/workers
```

| Cambios | 1 | 2 | 4 | 8 | 16 workers |
|---|---|---|---|---|---|
| 1.000 | 985 ms | 476 ms (2,07×) | 227 ms (4,33×) | 121 ms (8,12×) | 92 ms (10,75×) |
| 10.000 | 9.212 ms | 4.913 ms (1,87×) | 2.446 ms (3,77×) | 1.344 ms (6,86×) | 962 ms (9,58×) |
| 50.000 | 45.509 ms | 24.723 ms (1,84×) | 10.771 ms (4,23×) | 6.256 ms (7,27×) | 4.421 ms (10,29×) |

## Punto de saturación

Con la demora simulada el speedup llega a 9,6–10,8× con 16 workers; con PostgreSQL se queda en
5,5–5,9×. La diferencia es lo que cuesta la base de datos:

- **Escritura del WAL en cada `COMMIT`.** Cada cambio es una transacción y cada `COMMIT` espera
  que el WAL llegue a disco. Más workers solapan esas esperas (por eso escala), pero todas pasan
  por el mismo disco y el mismo proceso que escribe el WAL. De 8 a 16 workers el tiempo baja
  solo ~20–25 %: ahí está la saturación.
- **CPU compartida.** PostgreSQL y el benchmark corren en los mismos 12 hilos. Con 16 workers
  hay 16 backends de PostgreSQL más las goroutines, así que ya hay más trabajo que núcleos.
- **Contención de filas.** En este benchmark no hay: `hash(id) mod N` manda todos los cambios de
  un activo al mismo worker, así que dos workers nunca esperan el mismo `FOR UPDATE`. La
  contención aparece entre réplicas o lotes concurrentes sobre el mismo activo (criterios 2 y 3),
  y ahí el bloqueo de fila serializa solo esa fila.
- **Límite del pool.** El pool es igual a los workers; si hubiera menos conexiones que workers,
  los sobrantes esperarían una conexión libre sin ganar nada. Por eso la configuración exige
  `WORKERS <= DB_MAX_CONEXIONES`. En la EC2 (`DB_MAX_CONEXIONES=4`, `max_connections=10` para
  las 2 réplicas) el techo práctico es 4 workers, ~2,8× según esta tabla.
- **Reparto desigual.** `hash(id) mod N` no deja exactamente la misma cantidad de cambios a cada
  worker; el que recibe más marca el final del lote.
- **Corridas atípicas con 50.000 cambios.** Con 1 y 2 workers hubo corridas de 125 s y de
  ~210 s frente a medianas de 71 s y 56 s. Son las corridas más largas, donde más WAL se
  acumula y donde más probable es que coincidan con un checkpoint de PostgreSQL o con carga del
  equipo. La mediana las deja por fuera; por eso el speedup de 2 workers con 50.000 (1,29×) es
  el dato menos estable de la tabla.
