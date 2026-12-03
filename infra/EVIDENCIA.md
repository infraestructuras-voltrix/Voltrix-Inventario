# Evidencia HU-INV-08 · Inventario desplegado en EC2 y en Floci

Índice de la evidencia por criterio de aceptación. Cada salida completa la genera un script, de
modo que el docente puede repetirla con el mismo comando ([README](README.md)).

| Fuente | Cómo se genera | Qué cubre |
|---|---|---|
| [`ec2/EVIDENCIA.md`](ec2/EVIDENCIA.md) | `infra/ec2/evidencia.sh > infra/ec2/EVIDENCIA.md` (AWS CLI + SSH, solo lectura) | Pila, tipo de instancia, región, grupo de seguridad, `/health` y puertos desde fuera, swap, `free -m`, `docker stats`, volumen |
| [`floci/EVIDENCIA.md`](floci/EVIDENCIA.md) | `infra/floci/evidencia.sh > infra/floci/EVIDENCIA.md` | Clúster, IAM, 2 pods, Service y endpoints, ConfigMap y Secret, PVC, reparto entre réplicas |
| Demo por criterios | `python -m scripts.demo.criterios --hu 08 --url <URL> [--ssh …] [--floci] --sin-color --rapido` | Los 7 criterios con ✓/✗/○; lo que no aplica sale omitido con su motivo |

## Estado por criterio

| # | Criterio | Estado | Evidencia |
|---|---|---|---|
| 1 | `/health` y activo semilla desde fuera de AWS | ✓ 03/12/2026 | Demo (abajo) + [`ec2/EVIDENCIA.md`](ec2/EVIDENCIA.md) |
| 2 | Solo el puerto de la API (+ 22 del CD), 5432 cerrado, swap, límites 128/256 MiB | ✓ 03/12/2026: `t3.micro` (1 GiB) creada con el IaC, swap de 1 GiB, límites 128/256 MiB, solo 7060 y 22 | Demo (abajo) + [`ec2/EVIDENCIA.md`](ec2/EVIDENCIA.md) |
| 3 | El catálogo sobrevive a reinicios, la semilla no se duplica | ✓ 03/12/2026: total 1270 y volumen anterior al último arranque de la API | Demo (abajo) + [`ec2/EVIDENCIA.md`](ec2/EVIDENCIA.md) |
| 4 | Fila del Directorio actualizada el mismo día | ☐ revisar la hoja | Contrato publicado ✓ (abajo) |
| 5 | 2/2 réplicas Ready, Service, ConfigMap, Secret | ✓ 03/12/2026: 2/2 Ready, 2 endpoints, `envFrom` del ConfigMap `inventario-config` y del Secret `inventario-db` | Demo (abajo) + [`floci/EVIDENCIA.md`](floci/EVIDENCIA.md) |
| 6 | Escritura por una réplica y lectura por la otra; borrado de un pod | ✓ 03/12/2026: A escribe y B lee (y al revés); al borrar un pod, 60/60 peticiones con 200 por el Service y el pod se recrea | Demo (abajo) |
| 7 | README de `infra/` reproducible y sin secretos en git | ◐ README ✓ y ningún secreto versionado ✓; falta que otra persona lo siga de punta a punta | [README](README.md) |

## Decisiones

- **La EC2 se pasó al IaC el 03/12/2026.** La primera se había creado a mano en la consola
  (`m7i-flex.large` de 8 GiB, sin swap), así que no cumplía «1 GiB» ni era reproducible. Se creó
  la pila `voltrix-inventario` (`t3.micro`) en paralelo, se copió la base con `pg_dump` (con los
  estados que habían cambiado los consumidores) y la pila adoptó la IP elástica publicada
  (`IpElasticaExistente`), así que la URL y la IP no cambiaron para nadie. La API estuvo sin
  responder 38 s + 12 s. La instancia vieja quedó detenida (no terminada) para poder volver
  atrás. Procedimiento: [README, sección 6](README.md#6-pasar-una-ec2-hecha-a-mano-a-la-pila-sin-cortar-el-servicio).
- **Puerto de la API en EC2: 7060.** Es el de la URL publicada en el Directorio
  (`http://inventario-voltrix.duckdns.org:7060`). Antes estaba fijado a mano en la instancia y
  la plantilla decía 8080; ahora es el parámetro `ApiPuerto` de
  [`ec2/parametros.env`](ec2/parametros.env), así que el IaC reproduce lo que está desplegado.
- **Puerto 22 abierto:** lo usa el CD (GitHub Actions) para desplegar y solo entra con la llave
  privada. PostgreSQL no se publica. Pendiente de confirmar con el docente; si exige «solo el
  puerto de la API», el CD pasa a SSM Session Manager en la entrega final.

## Floci · 03/12/2026

Clúster recreado desde cero con `infra/floci/crear.sh` y `infra/floci/desplegar-app.sh` (imagen
`47cf254`, con la escritura real de HU-INV-05):

```text
$ source infra/floci/entorno.sh
$ python -m scripts.demo.criterios --hu 08 --floci --solo 5,6 --rapido --sin-color
  ✓ HU-08 · Criterio 5: Deployment inventario: 2/2 réplicas Ready (se esperaban 2/2)
  ✓ HU-08 · Criterio 5: Service inventario con 2 endpoints listos (se esperaban 2)
  ✓ HU-08 · Criterio 5: la configuración llega por el ConfigMap inventario-config
  ✓ HU-08 · Criterio 5: la contraseña llega por el Secret inventario-db
  ✓ HU-08 · Criterio 5: el ConfigMap y el Secret existen en el namespace
  ✓ HU-08 · Criterio 6: POST por A → 200 actualizado (en_mantenimiento, 2026-12-03T18:00:24Z)
  ✓ HU-08 · Criterio 6: la réplica B ve lo que escribió A: en_mantenimiento
  ✓ HU-08 · Criterio 6: POST por B → 200 actualizado (operativo, 2026-12-03T18:00:25Z)
  ✓ HU-08 · Criterio 6: la réplica A ve lo que escribió B: operativo
  ✓ HU-08 · Criterio 6: el Service siguió respondiendo: 60/60 con 200
  ✓ HU-08 · Criterio 6: el pod se recreó: 2 réplicas Ready y inventario-76694669f7-l2rld ya no está
  Todo salió como se esperaba (11 comprobaciones)
```

Cada réplica se consulta por su propio `kubectl port-forward pod/…` (no por el Service), así que
A y B son de verdad pods distintos; el borrado se hace mientras corren 60 peticiones por
`kubectl proxy` hacia el Service.

## EC2 · 03/12/2026 (después de pasarla al IaC)

Demo ejecutada desde un equipo del equipo 1 (fuera de AWS) contra la EC2 en vivo, con
`X-Equipo-Consumidor: equipo-1` y SSH de solo lectura; la salida completa de la instancia está en
[`ec2/EVIDENCIA.md`](ec2/EVIDENCIA.md):

```text
$ python -m scripts.demo.criterios --hu 08 --url http://inventario-voltrix.duckdns.org:7060 \
    --ssh ubuntu@inventario-voltrix.duckdns.org --ssh-llave <llave> --rapido --sin-color
  ✓ HU-08 · Criterio 1: /health → estado disponible, baseDatos ok, versión 12ab43f
  ✓ HU-08 · Criterio 1: GET /activos/PL-001-PS-07 → id PL-001-PS-07, plantaId PL-001
  ✓ HU-08 · Criterio 2: inventario-voltrix.duckdns.org:7060 (API) acepta conexiones
  ✓ HU-08 · Criterio 2: inventario-voltrix.duckdns.org:5432 (PostgreSQL) NO acepta conexiones desde fuera
  ✓ HU-08 · Criterio 2: la swap está activa
  ✓ HU-08 · Criterio 2: api: límite 128 MiB (≤ 128 MiB) y restart unless-stopped
  ✓ HU-08 · Criterio 2: db: límite 256 MiB (≤ 256 MiB) y restart unless-stopped
  ✓ HU-08 · Criterio 2: el host no escucha en el 5432 (PostgreSQL solo en la red del compose)
  ✓ HU-08 · Criterio 3: total de activos 1270 (se esperaba 1270: la semilla no se duplicó)
  ✓ HU-08 · Criterio 3: el volumen es anterior al último arranque de la API: los datos sobrevivieron al redespliegue
  ✓ HU-08 · Criterio 4: GET /openapi.yaml → 200, OpenAPI 3.0.3, «Voltrix Energy · Inventario de Activos» v1.0.0
  ○ HU-08 · Criterio 4: la fila del Directorio coincide con estas URL (omitido: hoja externa: se revisa a mano)
  ✓ HU-08 · Criterio 7: existe infra/README.md
  ✓ HU-08 · Criterio 7: ningún secreto versionado
```

## Desde fuera de AWS · 02/12/2026

Demo ejecutada desde un equipo del equipo 1 (fuera de AWS) contra la EC2 en vivo, con
`X-Equipo-Consumidor: equipo-1`, sin SSH ni Floci:

```text
$ python -m scripts.demo.criterios --hu 08 --url http://inventario-voltrix.duckdns.org:7060 --rapido --sin-color
  ✓ HU-08 · Criterio 1: /health → estado disponible, baseDatos ok, versión 3421886
  ✓ HU-08 · Criterio 1: GET /activos/PL-001-PS-07 → id PL-001-PS-07, plantaId PL-001
  ✓ HU-08 · Criterio 2: inventario-voltrix.duckdns.org:7060 (API) acepta conexiones
  ✓ HU-08 · Criterio 2: inventario-voltrix.duckdns.org:5432 (PostgreSQL) NO acepta conexiones desde fuera
  ✓ HU-08 · Criterio 3: total de activos 1270 (se esperaba 1270: la semilla no se duplicó)
  ✓ HU-08 · Criterio 4: GET /openapi.yaml → 200, OpenAPI 3.0.3, «Voltrix Energy · Inventario de Activos» v1.0.0
  ✓ HU-08 · Criterio 7: ningún secreto versionado
```

Puertos de `inventario-voltrix.duckdns.org` (`3.133.178.48`) vistos desde fuera: **7060 y 22
abiertos**; 8080, 5432, 80 y 443 cerrados o filtrados.
