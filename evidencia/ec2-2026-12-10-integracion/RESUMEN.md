# Integración repetida · EC2 nueva (t3.micro, 1 GiB), con medición durante la prueba

Fecha: **2026-12-10 03:22 – 03:31 UTC** (09/12, 22:22 – 22:31 hora Colombia).

- Host: `http://inventario-voltrix.duckdns.org:7060`, versión desplegada `41223cc` (= `main`).
- Consumidores en la ventana: **E2 · Telemetría** y **E6 · Mantenimiento**.
- La medición de recursos corrió en la EC2 **durante** las llamadas: un bucle con `nohup`
  que cada ~7 s anota la hora UTC, `docker stats --no-stream` y `free -m`.

## Archivos

| Archivo | Contenido |
|---|---|
| `api.log` | `docker compose logs --since 2026-12-10T03:20:00Z api`, original y sin filtrar |
| `equipo-2.log`, `equipo-6.log` | las líneas de `api.log` de cada equipo (`grep '"equipo":"equipo-N"'`) |
| `recursos.txt` | 73 muestras de `docker stats` + `free -m`, de 03:22:47 a 03:31:12 UTC |
| `estado.txt` | foto final: `/health`, `free -m`, `docker stats`, `uptime` |

## Llamadas por equipo (header `X-Equipo-Consumidor`)

| Equipo | Peticiones | Operación | Ventana (UTC) | Resultado | Duración máx. |
|---|---|---|---|---|---|
| E6 · Mantenimiento | 35 | `GET /activos` | 03:24:09 – 03:25:45 | 35 × 200 | 4,8 ms |
| E2 · Telemetría | 3 | `POST /activos/consulta` | 03:29:54 – 03:29:57 | 3 × 200 | 1,0 ms |

Fuera de estas dos ventanas, `api.log` solo tiene el healthcheck de Docker a `/health`.

## Recursos durante la prueba (picos de `recursos.txt`)

| | Reposo (03:22:47) | Pico en la ventana | Límite |
|---|---|---|---|
| Contenedor `api` | 7,7 MiB, 0 % CPU | 10,0 MiB, 2,7 % CPU | 128 MiB |
| Contenedor `db` | 18,0 MiB, 0 % CPU | 19,3 MiB, 3,8 % CPU | 256 MiB |
| Host: memoria disponible | 485 MiB | mínimo 471 MiB | 909 MiB |
| Host: swap usada | 69 MiB | 69 MiB (sin cambio) | 1023 MiB |

Con los dos equipos llamando, la API usó menos del 8 % de su límite de memoria, la BD menos del 8 %,
y el host conservó más de 470 MiB disponibles sin tocar más swap.
