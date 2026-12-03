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
| 1 | `/health` y activo semilla desde fuera de AWS | ✓ 02/12/2026 | Demo (abajo) |
| 2 | Solo el puerto de la API (+ 22 del CD), 5432 cerrado, swap, límites 128/256 MiB | ◐ puertos ✓ desde fuera; swap y límites pendientes de `ec2/evidencia.sh` | Demo (abajo) + `ec2/EVIDENCIA.md` |
| 3 | El catálogo sobrevive a reinicios, la semilla no se duplica | ◐ total 1270 ✓; volumen anterior al último despliegue pendiente (SSH) | Demo (abajo) + `ec2/EVIDENCIA.md` |
| 4 | Fila del Directorio actualizada el mismo día | ☐ revisar la hoja | Contrato publicado ✓ (abajo) |
| 5 | 2/2 réplicas Ready, Service, ConfigMap, Secret | ✓ 01/12/2026 (pods y Service); ConfigMap/Secret pendientes de la nueva sección | `floci/EVIDENCIA.md` |
| 6 | Escritura por una réplica y lectura por la otra; borrado de un pod | ☐ pendiente de ejecutar con la imagen `3421886` (trae la escritura real de HU-INV-05) | Demo `--floci --solo 5,6` |
| 7 | README de `infra/` reproducible y sin secretos en git | ◐ README ✓ y ningún secreto versionado ✓; falta que otra persona lo siga de punta a punta | [README](README.md) |

## Decisiones

- **Puerto de la API en EC2: 7060.** Es el de la URL publicada en el Directorio
  (`http://inventario-voltrix.duckdns.org:7060`). Antes estaba fijado a mano en la instancia y
  la plantilla decía 8080; ahora es el parámetro `ApiPuerto` de
  [`ec2/parametros.env`](ec2/parametros.env), así que el IaC reproduce lo que está desplegado.
- **Puerto 22 abierto:** lo usa el CD (GitHub Actions) para desplegar y solo entra con la llave
  privada. PostgreSQL no se publica. Pendiente de confirmar con el docente; si exige «solo el
  puerto de la API», el CD pasa a SSM Session Manager en la entrega final.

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
