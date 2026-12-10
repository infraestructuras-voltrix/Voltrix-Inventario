# Evidencia de consumo real · EC2 nueva (t3.micro, 1 GiB)

Respaldo tomado el 2026-12-10 01:55 UTC (09/12 hora Colombia) por SSH, antes de que un nuevo despliegue recree el contenedor `api` y se pierdan sus logs.

- Host: `inventario-voltrix.duckdns.org:7060` (instancia `ip-172-31-12-165`)
- Versión desplegada: `41223cc` (= `main`), contenedor arriba desde 2026-12-08 22:04 UTC
- `api.log`: salida completa de `docker compose logs --timestamps api` (original, sin filtrar)
- `equipo-2.log`, `equipo-4.log`, `equipo-5.log`, `equipo-6.log`: las líneas de `api.log` de cada
  equipo consumidor, sacadas con `grep '"equipo":"equipo-N"' api.log`
- `estado.txt`: `/health`, `docker compose ps`, `docker stats --no-stream`, `free -m` e imagen

## Llamadas por equipo consumidor (header `X-Equipo-Consumidor`)

| Equipo | Archivo | Peticiones | Operaciones | Ventana (UTC) |
|---|---|---|---|---|
| E2 · Telemetría | `equipo-2.log` | 93 | `POST /activos/consulta` → 200 | 2026-12-09 18:15 – 18:19 |
| E5 · Pronóstico | `equipo-5.log` | 45 | `GET /plantas/{id}` y `GET /activos` → 200 | 2026-12-09 01:47 – 01:51 |
| E6 · Mantenimiento | `equipo-6.log` | 16 | `GET /activos`, `GET /plantas` → 200 (más 8 `//ruta` → 307) | 2026-12-10 01:40 |
| E4 · Reportes | `equipo-4.log` | 2 | `GET /plantas`, `GET /activos/{id}` → 200 | 2026-12-09 23:16 |

El resto de `api.log` (9.981 líneas) son peticiones sin `X-Equipo-Consumidor` válido
(`"equipo":"desconocido"`, sobre todo el healthcheck de Docker a `/health`) y las 2 líneas de arranque.

## Memoria

`docker stats` y `free -m` de `estado.txt` son una foto **posterior** a las llamadas (API 7,6 MiB / 128 MiB; BD 18 MiB / 256 MiB; 474 MiB disponibles, swap 69 MiB usada). La medición *durante* la prueba está en [`../ec2-2026-12-10-integracion/`](../ec2-2026-12-10-integracion/RESUMEN.md).
