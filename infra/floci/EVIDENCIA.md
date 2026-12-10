# Evidencia Floci EKS · 2026-12-09T20:38:49-05:00

## Floci

```
NAME                    IMAGE               STATUS
voltrix-floci-floci-1   floci/floci:2.5.0   Up 3 minutes (healthy)
```

## Clúster (aws eks describe-cluster)

```
---------------------------------------------------------------------------
|                             DescribeCluster                             |
+----------+--------------------------------------------------------------+
|  endpoint|  https://localhost:6500                                      |
|  estado  |  ACTIVE                                                      |
|  nombre  |  voltrix-inventario                                          |
|  rol     |  arn:aws:iam::000000000000:role/voltrix-inventario-cluster   |
|  version |  1.33                                                        |
+----------+--------------------------------------------------------------+
||                               subredes                                ||
|+-----------------------------------------------------------------------+|
||  subnet-3d190be1                                                      ||
||  subnet-7bab816e                                                      ||
|+-----------------------------------------------------------------------+|
```

## Rol del clúster: políticas adjuntas

```
--------------------------------------------------------------------------------
|                           ListAttachedRolePolicies                           |
+------------------------------------------------------------------------------+
||                              AttachedPolicies                              ||
|+-------------------------------------------------+--------------------------+|
||                    PolicyArn                    |       PolicyName         ||
|+-------------------------------------------------+--------------------------+|
||  arn:aws:iam::aws:policy/AmazonEKSClusterPolicy |  AmazonEKSClusterPolicy  ||
|+-------------------------------------------------+--------------------------+|
```

## Usuario de despliegue: política en línea

```
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Action": "eks:DescribeCluster",
            "Effect": "Allow",
            "Resource": "arn:aws:eks:us-east-1:000000000000:cluster/voltrix-inventario",
            "Sid": "LeerSoloEsteCluster"
        }
    ]
}
```

## kubectl get nodes (contexto floci-inventario)

```
NAME                               STATUS   ROLES                  AGE     VERSION        INTERNAL-IP   EXTERNAL-IP   OS-IMAGE           KERNEL-VERSION   CONTAINER-RUNTIME
i-e4b0f81dfda73006a.ec2.internal   Ready    control-plane,master   2m56s   v1.33.1+k3s1   10.40.2.10    <none>        K3s v1.33.1+k3s1   7.3.6-arch1-1    containerd://2.0.5-k3s1
```

## kubectl get pods -A

```
NAMESPACE     NAME                                      READY   STATUS    RESTARTS   AGE
inventario    inventario-f57b88c69-kw9pp                1/1     Running   0          56s
inventario    inventario-f57b88c69-rp7wn                1/1     Running   0          58s
inventario    postgres-0                                1/1     Running   0          2m14s
kube-system   coredns-697968c856-k9jzc                  1/1     Running   0          2m50s
kube-system   local-path-provisioner-774c6665dc-6x7dd   1/1     Running   0          2m50s
kube-system   metrics-server-6f4c6675d5-vd8f2           1/1     Running   0          2m50s
```

## Inventario: pods (2 réplicas de la API y PostgreSQL)

```
NAME                         READY   STATUS    RESTARTS   AGE     IP           NODE                               NOMINATED NODE   READINESS GATES
inventario-f57b88c69-kw9pp   1/1     Running   0          57s     10.42.0.15   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
inventario-f57b88c69-rp7wn   1/1     Running   0          59s     10.42.0.14   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
postgres-0                   1/1     Running   0          2m15s   10.42.0.8    i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
```

## Inventario: Deployment y StatefulSet

```
NAME                         READY   UP-TO-DATE   AVAILABLE   AGE     CONTAINERS   IMAGES                                                                                             SELECTOR
deployment.apps/inventario   2/2     2            2           2m15s   api          ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:41223cc544b826c1a8d63739af032bf3c1377316   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario

NAME                        READY   AGE     CONTAINERS   IMAGES
statefulset.apps/postgres   1/1     2m15s   postgres     postgres:16-alpine
```

## Inventario: Services y endpoints de la API

```
NAME         TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE     SELECTOR
inventario   ClusterIP   10.100.24.173   <none>        8080/TCP   2m16s   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario
postgres     ClusterIP   None            <none>        5432/TCP   2m16s   app.kubernetes.io/name=postgres

NAME               ADDRESSTYPE   PORTS   ENDPOINTS               AGE
inventario-sqrcr   IPv4          8080    10.42.0.14,10.42.0.15   2m16s
```

## Inventario: imagen desplegada

```
ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:41223cc544b826c1a8d63739af032bf3c1377316
```

## Inventario: ConfigMap y Secret (envFrom)

```
NAME                          DATA   AGE
configmap/inventario-config   11     2m17s
configmap/kube-root-ca.crt    1      2m19s

NAME                   TYPE     DATA   AGE
secret/inventario-db   Opaque   1      2m18s

$ kubectl get deployment inventario -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].envFrom}'
[{"configMapRef":{"name":"inventario-config"}},{"secretRef":{"name":"inventario-db"}}]

$ kubectl get configmap inventario-config -o jsonpath='{.data}'
{"ADMISION_MAX_CONCURRENTES":"32","DB_MAX_CONEXIONES":"4","LOG_NIVEL":"info","PGCONNECT_TIMEOUT":"1","PGDATABASE":"inventario","PGHOST":"postgres","PGPORT":"5432","PGSSLMODE":"disable","PGUSER":"inventario","PUERTO":"8080","WORKERS":"4"}

$ kubectl describe secret inventario-db   (solo claves y tamaños)
Data
====
PGPASSWORD:  32 bytes
```

## Inventario: PVC de PostgreSQL (local-path)

```
NAME              STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE     VOLUMEMODE
data-postgres-0   Bound    pvc-542009dd-0200-43bd-bb5f-2db1454110f1   1Gi        RWO            local-path     <unset>                 2m18s   Filesystem
```

## Inventario: consulta por port-forward

```
$ kubectl port-forward -n inventario svc/inventario 42351:8080
$ curl http://localhost:42351/health
{"estado":"disponible","baseDatos":"ok","version":"41223cc544b826c1a8d63739af032bf3c1377316","tiempoActivoSeg":61}

HTTP 200
$ curl http://localhost:42351/activos?limit=1
{"datos":[{"id":"PL-001-BB-01","plantaId":"PL-001","tipo":"banco_baterias","estado":"operativo","capacidadNominalKw":30,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"}],"total":1270,"limit":1,"offset":0}

HTTP 200
```

## Inventario: reparto de peticiones entre las réplicas

```
$ kubectl run (curlimages/curl) → 20 × GET http://inventario.inventario.svc:8080/activos?limit=1
200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 

$ kubectl logs -l app.kubernetes.io/name=inventario,app.kubernetes.io/component=api --prefix | grep '"msg":"petición"' | grep 6b1a02b0-0000-4000-8000  (peticiones por réplica)
     14 [pod/inventario-f57b88c69-kw9pp/api]
      6 [pod/inventario-f57b88c69-rp7wn/api]
```

## HU-INV-06: mismo lote con 1 y 4 workers, y carrera entre las 2 réplicas

Salida completa de la demo sobre el clúster recreado en limpio, con la imagen `41223cc` de `main` (la API vuelve a su configuración al terminar y la planta de prueba se borra):

```
$ python -m scripts.demo.criterios --hu 06 --floci --rapido --sin-color
════════════════════════════════════════════════════════════════════
  Inventario de Activos · Demo por criterios · API: http://127.0.0.1:41909/api/v1/namespaces/inventario/services/inventario:8080/proxy
════════════════════════════════════════════════════════════════════
   ▸ Preparación para copiar los curl de ejemplo:
       export DEMO_URL=http://127.0.0.1:41909/api/v1/namespaces/inventario/services/inventario:8080/proxy
   ℹ docker compose local: docker compose -p voltrix-inventario -f docker-compose.yaml -f docker-compose.override.yaml ps

════════════════════════════════════════════════════════════════════
  HU-INV-06 · Lotes de estado en paralelo sin perder consistencia
════════════════════════════════════════════════════════════════════
   ℹ Como Voltrix requiero que los lotes de estado se procesen en paralelo sin perder
   ℹ consistencia: el resultado no depende del número de workers ni del orden de llegada.
   ℹ API y base de datos: Floci (2 réplicas detrás del Service).

━━ Criterio 1
   El mismo lote con 1 worker y con 4 workers → resultados, resumen y estado final en la
   base de datos idénticos.
   ℹ En Floci se compara 1 contra 4: PostgreSQL acepta 10 conexiones y las 2 réplicas abren hasta DB_MAX_CONEXIONES cada una (2 × 8 = 16 no cabe; 2 × 4 = 8 sí).
   ℹ Configuración actual de la API: WORKERS=por defecto, DB_MAX_CONEXIONES=por defecto
   ℹ Catálogo de prueba: planta HU06-2686405c611344a79c5546cc5a2695b9 con 99 activos; el lote trae 100 cambios (uno con id inexistente).
   🔎 Primeros cambios del lote
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-01", "estado": "en_mantenimiento", "actualizadoEn": "2026-11-29T14:01:00Z"}
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-02", "estado": "operativo", "actualizadoEn": "2026-11-29T14:00:00Z"}
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-03", "estado": "fuera_de_servicio", "actualizadoEn": "2026-11-29T13:59:00Z"}
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-04", "estado": "en_mantenimiento", "actualizadoEn": "2026-11-29T14:00:00Z"}
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-05", "estado": "operativo", "actualizadoEn": "2026-11-29T14:01:00Z"}
       {"id": "HU06-2686405c611344a79c5546cc5a2695b9-PS-06", "estado": "fuera_de_servicio", "actualizadoEn": "2026-11-29T14:01:00Z"}
       …
   ▸ Reiniciar la API con 1 worker(s):
       kubectl -n inventario set env deployment/inventario -c api WORKERS=1 DB_MAX_CONEXIONES=4
       kubectl -n inventario rollout status deployment/inventario
   ▸ Mismo catálogo de partida:
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'UPDATE activos SET estado = CASE WHEN id IN ('"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-05'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-11'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-17'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-23'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-29'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-35'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-41'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-47'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-53'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-59'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-65'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-71'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-77'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-83'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-89'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-95'"'"') THEN '"'"'fuera_de_servicio'"'"' ELSE '"'"'operativo'"'"' END, actualizado_en = '"'"'2026-11-29T14:00:00Z'"'"' WHERE planta_id = '"'"'HU06-2686405c611344a79c5546cc5a2695b9'"'"''

   Telemetría (equipo-2) ▶ POST /activos/actualizaciones-estado
     cambios: [100 cambios]
   ◀ 200  (3278 ms)  workers=1 duracionMs=3271
   ▸ Reiniciar la API con 4 worker(s):
       kubectl -n inventario set env deployment/inventario -c api WORKERS=4 DB_MAX_CONEXIONES=4
       kubectl -n inventario rollout status deployment/inventario
   ▸ Mismo catálogo de partida:
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'UPDATE activos SET estado = CASE WHEN id IN ('"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-05'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-11'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-17'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-23'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-29'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-35'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-41'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-47'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-53'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-59'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-65'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-71'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-77'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-83'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-89'"'"', '"'"'HU06-2686405c611344a79c5546cc5a2695b9-PS-95'"'"') THEN '"'"'fuera_de_servicio'"'"' ELSE '"'"'operativo'"'"' END, actualizado_en = '"'"'2026-11-29T14:00:00Z'"'"' WHERE planta_id = '"'"'HU06-2686405c611344a79c5546cc5a2695b9'"'"''

   Telemetría (equipo-2) ▶ POST /activos/actualizaciones-estado
     cambios: [100 cambios]
   ◀ 200  (46 ms)  workers=4 duracionMs=39
   ▸ Devolver la API a su configuración:
       kubectl -n inventario set env deployment/inventario -c api WORKERS- DB_MAX_CONEXIONES-
       kubectl -n inventario rollout status deployment/inventario
   🔎 Comparación lado a lado (huella = sha256 de los resultados o de las filas)
                                         WORKERS=1       WORKERS=4
       HTTP                                    200             200
       workers (respuesta)                       1               4
       duracionMs                             3271              39
       resumen.actualizado                      33              33
       resumen.sin_cambios                      17              17
       resumen.anterior                         17              17
       resumen.conflicto                        16              16
       resumen.transicion_invalida              16              16
       resumen.desconocido                       1               1
       huella de resultados           53e385fb7b0e    53e385fb7b0e
       huella de la BD final          158c19b428cb    158c19b428cb
   ✓ cada corrida responde 200 con los resultados esperados, en orden
   ✓ mismos resultados y mismo resumen con 1 y con 4 workers
   ✓ mismo estado final en PostgreSQL (99 filas)

━━ Criterio 4
   `workers` = min(WORKERS, tamaño del lote) y `duracionMs` > 0.
   ✓ WORKERS=1: workers=1 (se esperaba 1), duracionMs=3271
   ✓ WORKERS=4: workers=4 (se esperaba 4), duracionMs=39
   ℹ El pool no supera su límite: la API no arranca si WORKERS > DB_MAX_CONEXIONES (app/core/config.go).

━━ Criterio 2
   Dos lotes concurrentes sobre el mismo activo → queda el evento válido más reciente, sin
   importar el orden de llegada.
   🔎 Los dos lotes de cada ronda (un activo propio por ronda, operativo desde las 14:00:00Z)
       nuevo: en_mantenimiento @ 2026-11-29T14:01:00Z
       viejo: fuera_de_servicio @ 2026-11-29T14:00:30Z
       orden de salida por ronda: viejo primero, nuevo primero, a la vez, viejo primero, nuevo primero, a la vez (retraso 0.3s)
   ▸ Evidencia en la base de datos (una fila por ronda):
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'SELECT id, estado, actualizado_en FROM activos WHERE planta_id = '"'"'HU06-ff9afdb4839e4243bb70e47e728cc7f4'"'"' ORDER BY id'
   🔎 Resultado de cada ronda
       ronda 1 · viejo primero · la API                 · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 2 · nuevo primero · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 3 · a la vez      · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 4 · viejo primero · la API                 · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 5 · nuevo primero · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 6 · a la vez      · la API                 · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
   ℹ En 3 de 6 rondas el lote viejo llegó primero y se aplicó; el nuevo lo reemplazó después. En las demás el viejo respondió «anterior».
   ✓ en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
   ✓ se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)

━━ Criterio 3
   El criterio 2 se cumple entre las 2 réplicas de Floci: cada lote entra por un pod
   distinto.
   ℹ Un port-forward por pod (no por el Service): A = inventario-f57b88c69-kw9pp, B = inventario-f57b88c69-rp7wn. El evento nuevo alterna de réplica.
   ▸ Comandos:
       kubectl -n inventario port-forward pod/inventario-f57b88c69-kw9pp :8080
       kubectl -n inventario port-forward pod/inventario-f57b88c69-rp7wn :8080
   🔎 Los dos lotes de cada ronda (un activo propio por ronda, operativo desde las 14:00:00Z)
       nuevo: en_mantenimiento @ 2026-11-29T14:01:00Z
       viejo: fuera_de_servicio @ 2026-11-29T14:00:30Z
       orden de salida por ronda: viejo primero, nuevo primero, a la vez, viejo primero, nuevo primero, a la vez (retraso 0.3s)
   ▸ Evidencia en la base de datos (una fila por ronda):
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'SELECT id, estado, actualizado_en FROM activos WHERE planta_id = '"'"'HU06-77c85cca4e3445358a8772bc4664e412'"'"' ORDER BY id'
   🔎 Resultado de cada ronda
       ronda 1 · viejo primero · nuevo→A, viejo→B       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 2 · nuevo primero · nuevo→B, viejo→A       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 3 · a la vez      · nuevo→A, viejo→B       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 4 · viejo primero · nuevo→B, viejo→A       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 5 · nuevo primero · nuevo→A, viejo→B       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 6 · a la vez      · nuevo→B, viejo→A       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
   ℹ En 3 de 6 rondas el lote viejo llegó primero y se aplicó; el nuevo lo reemplazó después. En las demás el viejo respondió «anterior».
   ✓ en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
   ✓ se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)

━━ Criterio 5
   Un error transitorio en un cambio solo afecta a ese cambio; el lote nunca queda a medias
   sin informar.
   ℹ No se puede provocar un error transitorio de PostgreSQL en un solo cambio desde fuera:
   ℹ lo prueban las pruebas del núcleo de lotes, que el CI corre con -race en cada PR.
   ▸ Pruebas del núcleo de lotes:
       go test -race -count=1 -run 'TestReintentaErrorTransitorio|TestErrorDetieneElLote' ./app/business/workers/
   ○ omitido go test del núcleo de lotes
     motivo: Go no está instalado aquí; el CI corre estas pruebas con -race en cada PR (T-INV-12)

━━ Criterio 6
   Benchmark 1k/10k/50k × 1/2/4/8/16 workers y explicación del punto de saturación (7).
   ○ omitido speedup y saturación
     motivo: los mide el benchmark: benchmarks/RESULTADOS.md (T-INV-05)

════════════════════════════════════════════════════════════════════
  Resumen
════════════════════════════════════════════════════════════════════
  ✓ HU-06 · Criterio 1: cada corrida responde 200 con los resultados esperados, en orden
  ✓ HU-06 · Criterio 1: mismos resultados y mismo resumen con 1 y con 4 workers
  ✓ HU-06 · Criterio 1: mismo estado final en PostgreSQL (99 filas)
  ✓ HU-06 · Criterio 4: WORKERS=1: workers=1 (se esperaba 1), duracionMs=3271
  ✓ HU-06 · Criterio 4: WORKERS=4: workers=4 (se esperaba 4), duracionMs=39
  ✓ HU-06 · Criterio 2: en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
  ✓ HU-06 · Criterio 2: se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)
  ✓ HU-06 · Criterio 3: en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
  ✓ HU-06 · Criterio 3: se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)
  ○ HU-06 · Criterio 5: go test del núcleo de lotes (omitido: Go no está instalado aquí; el CI corre estas pruebas con -race en cada PR (T-INV-12))
  ○ HU-06 · Criterios 6 y 7: speedup y saturación (omitido: los mide el benchmark: benchmarks/RESULTADOS.md (T-INV-05))

  Todo salió como se esperaba (9 comprobaciones, 2 omitidas)
```

## Versión final `0dea793` · 10/12/2026

Floci actualizado a la imagen de la versión final (`IMAGEN_API=…:0dea793… infra/floci/desplegar-app.sh`, mismo SHA que la EC2) y verificado con las dos demos de réplicas. Resultado: 20 comprobaciones, 0 fallas.

### `python -m scripts.demo.criterios --hu 06 --floci`

```text
════════════════════════════════════════════════════════════════════
  Inventario de Activos · Demo por criterios · API: http://localhost:18096/api/v1/namespaces/inventario/services/inventario:8080/proxy
════════════════════════════════════════════════════════════════════
   ▸ Preparación para copiar los curl de ejemplo:
       export DEMO_URL=http://localhost:18096/api/v1/namespaces/inventario/services/inventario:8080/proxy
   ℹ docker compose local no disponible: el servicio «api» no está corriendo en el proyecto voltrix-inventario

════════════════════════════════════════════════════════════════════
  HU-INV-06 · Lotes de estado en paralelo sin perder consistencia
════════════════════════════════════════════════════════════════════
   ℹ Como Voltrix requiero que los lotes de estado se procesen en paralelo sin perder
   ℹ consistencia: el resultado no depende del número de workers ni del orden de llegada.
   ℹ API y base de datos: Floci (2 réplicas detrás del Service).

━━ Criterio 1
   El mismo lote con 1 worker y con 4 workers → resultados, resumen y estado final en la
   base de datos idénticos.
   ℹ En Floci se compara 1 contra 4: PostgreSQL acepta 10 conexiones y las 2 réplicas abren hasta DB_MAX_CONEXIONES cada una (2 × 8 = 16 no cabe; 2 × 4 = 8 sí).
   ℹ Configuración actual de la API: WORKERS=por defecto, DB_MAX_CONEXIONES=por defecto
   ℹ Catálogo de prueba: planta HU06-f55aef00bd8c4d1ca792acb435a12d64 con 99 activos; el lote trae 100 cambios (uno con id inexistente).
   🔎 Primeros cambios del lote
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-01", "estado": "en_mantenimiento", "actualizadoEn": "2026-11-29T14:01:00Z"}
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-02", "estado": "operativo", "actualizadoEn": "2026-11-29T14:00:00Z"}
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-03", "estado": "fuera_de_servicio", "actualizadoEn": "2026-11-29T13:59:00Z"}
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-04", "estado": "en_mantenimiento", "actualizadoEn": "2026-11-29T14:00:00Z"}
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-05", "estado": "operativo", "actualizadoEn": "2026-11-29T14:01:00Z"}
       {"id": "HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-06", "estado": "fuera_de_servicio", "actualizadoEn": "2026-11-29T14:01:00Z"}
       …
   ▸ Reiniciar la API con 1 worker(s):
       kubectl -n inventario set env deployment/inventario -c api WORKERS=1 DB_MAX_CONEXIONES=4
       kubectl -n inventario rollout status deployment/inventario
   ▸ Mismo catálogo de partida:
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'UPDATE activos SET estado = CASE WHEN id IN ('"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-05'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-11'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-17'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-23'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-29'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-35'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-41'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-47'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-53'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-59'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-65'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-71'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-77'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-83'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-89'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-95'"'"') THEN '"'"'fuera_de_servicio'"'"' ELSE '"'"'operativo'"'"' END, actualizado_en = '"'"'2026-11-29T14:00:00Z'"'"' WHERE planta_id = '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64'"'"''

   Telemetría (equipo-2) ▶ POST /activos/actualizaciones-estado
     cambios: [100 cambios]
   ◀ 200  (86 ms)  workers=1 duracionMs=79
   ▸ Reiniciar la API con 4 worker(s):
       kubectl -n inventario set env deployment/inventario -c api WORKERS=4 DB_MAX_CONEXIONES=4
       kubectl -n inventario rollout status deployment/inventario
   ▸ Mismo catálogo de partida:
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'UPDATE activos SET estado = CASE WHEN id IN ('"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-05'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-11'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-17'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-23'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-29'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-35'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-41'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-47'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-53'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-59'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-65'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-71'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-77'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-83'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-89'"'"', '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64-PS-95'"'"') THEN '"'"'fuera_de_servicio'"'"' ELSE '"'"'operativo'"'"' END, actualizado_en = '"'"'2026-11-29T14:00:00Z'"'"' WHERE planta_id = '"'"'HU06-f55aef00bd8c4d1ca792acb435a12d64'"'"''

   Telemetría (equipo-2) ▶ POST /activos/actualizaciones-estado
     cambios: [100 cambios]
   ◀ 200  (42 ms)  workers=4 duracionMs=36
   ▸ Devolver la API a su configuración:
       kubectl -n inventario set env deployment/inventario -c api WORKERS- DB_MAX_CONEXIONES-
       kubectl -n inventario rollout status deployment/inventario
   🔎 Comparación lado a lado (huella = sha256 de los resultados o de las filas)
                                         WORKERS=1       WORKERS=4
       HTTP                                    200             200
       workers (respuesta)                       1               4
       duracionMs                               79              36
       resumen.actualizado                      33              33
       resumen.sin_cambios                      17              17
       resumen.anterior                         17              17
       resumen.conflicto                        16              16
       resumen.transicion_invalida              16              16
       resumen.desconocido                       1               1
       huella de resultados           e1aa428fc5e8    e1aa428fc5e8
       huella de la BD final          b557a473cd39    b557a473cd39
   ✓ cada corrida responde 200 con los resultados esperados, en orden
   ✓ mismos resultados y mismo resumen con 1 y con 4 workers
   ✓ mismo estado final en PostgreSQL (99 filas)

━━ Criterio 4
   `workers` = min(WORKERS, tamaño del lote) y `duracionMs` > 0.
   ✓ WORKERS=1: workers=1 (se esperaba 1), duracionMs=79
   ✓ WORKERS=4: workers=4 (se esperaba 4), duracionMs=36
   ℹ El pool no supera su límite: la API no arranca si WORKERS > DB_MAX_CONEXIONES (app/core/config.go).

━━ Criterio 2
   Dos lotes concurrentes sobre el mismo activo → queda el evento válido más reciente, sin
   importar el orden de llegada.
   🔎 Los dos lotes de cada ronda (un activo propio por ronda, operativo desde las 14:00:00Z)
       nuevo: en_mantenimiento @ 2026-11-29T14:01:00Z
       viejo: fuera_de_servicio @ 2026-11-29T14:00:30Z
       orden de salida por ronda: viejo primero, nuevo primero, a la vez, viejo primero, nuevo primero, a la vez (retraso 0.3s)
   ▸ Evidencia en la base de datos (una fila por ronda):
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'SELECT id, estado, actualizado_en FROM activos WHERE planta_id = '"'"'HU06-7ff4c4deaea743db9f745ddf5593519e'"'"' ORDER BY id'
   🔎 Resultado de cada ronda
       ronda 1 · viejo primero · la API                 · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 2 · nuevo primero · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 3 · a la vez      · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 4 · viejo primero · la API                 · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 5 · nuevo primero · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 6 · a la vez      · la API                 · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
   ℹ En 2 de 6 rondas el lote viejo llegó primero y se aplicó; el nuevo lo reemplazó después. En las demás el viejo respondió «anterior».
   ✓ en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
   ✓ se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)

━━ Criterio 3
   El criterio 2 se cumple entre las 2 réplicas de Floci: cada lote entra por un pod
   distinto.
   ℹ Un port-forward por pod (no por el Service): A = inventario-866ffd969d-d4kh5, B = inventario-866ffd969d-hsbzr. El evento nuevo alterna de réplica.
   ▸ Comandos:
       kubectl -n inventario port-forward pod/inventario-866ffd969d-d4kh5 :8080
       kubectl -n inventario port-forward pod/inventario-866ffd969d-hsbzr :8080
   🔎 Los dos lotes de cada ronda (un activo propio por ronda, operativo desde las 14:00:00Z)
       nuevo: en_mantenimiento @ 2026-11-29T14:01:00Z
       viejo: fuera_de_servicio @ 2026-11-29T14:00:30Z
       orden de salida por ronda: viejo primero, nuevo primero, a la vez, viejo primero, nuevo primero, a la vez (retraso 0.3s)
   ▸ Evidencia en la base de datos (una fila por ronda):
       kubectl -n inventario exec -i postgres-0 -c postgres -- psql -U inventario -d inventario -c 'SELECT id, estado, actualizado_en FROM activos WHERE planta_id = '"'"'HU06-4a7b4096a4654aa6a67d389d43a3f84c'"'"' ORDER BY id'
   🔎 Resultado de cada ronda
       ronda 1 · viejo primero · nuevo→A, viejo→B       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 2 · nuevo primero · nuevo→B, viejo→A       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 3 · a la vez      · nuevo→A, viejo→B       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 4 · viejo primero · nuevo→B, viejo→A       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 5 · nuevo primero · nuevo→A, viejo→B       · viejo → anterior    · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
       ronda 6 · a la vez      · nuevo→B, viejo→A       · viejo → actualizado · nuevo → actualizado · BD: en_mantenimiento @ 2026-11-29T14:01:00Z ✓
   ℹ En 3 de 6 rondas el lote viejo llegó primero y se aplicó; el nuevo lo reemplazó después. En las demás el viejo respondió «anterior».
   ✓ en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
   ✓ se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)

━━ Criterio 5
   Un error transitorio en un cambio solo afecta a ese cambio; el lote nunca queda a medias
   sin informar.
   ℹ No se puede provocar un error transitorio de PostgreSQL en un solo cambio desde fuera:
   ℹ lo prueban las pruebas del núcleo de lotes, que el CI corre con -race en cada PR.
   ▸ Pruebas del núcleo de lotes:
       go test -race -count=1 -run 'TestReintentaErrorTransitorio|TestErrorDetieneElLote' ./app/business/workers/
   ○ omitido go test del núcleo de lotes
     motivo: Go no está instalado aquí; el CI corre estas pruebas con -race en cada PR (T-INV-12)

━━ Criterio 6
   Benchmark 1k/10k/50k × 1/2/4/8/16 workers y explicación del punto de saturación (7).
   ○ omitido speedup y saturación
     motivo: los mide el benchmark: benchmarks/RESULTADOS.md (T-INV-05)

════════════════════════════════════════════════════════════════════
  Resumen
════════════════════════════════════════════════════════════════════
  ✓ HU-06 · Criterio 1: cada corrida responde 200 con los resultados esperados, en orden
  ✓ HU-06 · Criterio 1: mismos resultados y mismo resumen con 1 y con 4 workers
  ✓ HU-06 · Criterio 1: mismo estado final en PostgreSQL (99 filas)
  ✓ HU-06 · Criterio 4: WORKERS=1: workers=1 (se esperaba 1), duracionMs=79
  ✓ HU-06 · Criterio 4: WORKERS=4: workers=4 (se esperaba 4), duracionMs=36
  ✓ HU-06 · Criterio 2: en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
  ✓ HU-06 · Criterio 2: se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)
  ✓ HU-06 · Criterio 3: en las 6 rondas queda en_mantenimiento @ 2026-11-29T14:01:00Z (el evento más reciente)
  ✓ HU-06 · Criterio 3: se probaron los dos órdenes de llegada (el viejo antes y después del nuevo)
  ○ HU-06 · Criterio 5: go test del núcleo de lotes (omitido: Go no está instalado aquí; el CI corre estas pruebas con -race en cada PR (T-INV-12))
  ○ HU-06 · Criterios 6 y 7: speedup y saturación (omitido: los mide el benchmark: benchmarks/RESULTADOS.md (T-INV-05))

  Todo salió como se esperaba (9 comprobaciones, 2 omitidas)
```

### `python -m scripts.demo.criterios --hu 08 --floci --solo 5,6`

```text
════════════════════════════════════════════════════════════════════
  Inventario de Activos · Demo por criterios · API: http://localhost:18096/api/v1/namespaces/inventario/services/inventario:8080/proxy
════════════════════════════════════════════════════════════════════
   ▸ Preparación para copiar los curl de ejemplo:
       export DEMO_URL=http://localhost:18096/api/v1/namespaces/inventario/services/inventario:8080/proxy
   ℹ docker compose local no disponible: el servicio «api» no está corriendo en el proyecto voltrix-inventario

════════════════════════════════════════════════════════════════════
  HU-INV-08 · Inventario desplegado en EC2 y en Floci
════════════════════════════════════════════════════════════════════
   ℹ Como equipo consumidor requiero acceder a Inventario en EC2 y en Floci para integrar mi
   ℹ servicio contra la versión real, en una URL publicada que no cambie sin aviso.
   ℹ Todas las peticiones van con X-Equipo-Consumidor: equipo-1.
   ℹ La URL es local: los criterios de la EC2 (1 a 4) no prueban el despliegue real.

━━ Criterio 5
   Dado el clúster EKS emulado en Floci, cuando se aplican los manifiestos, entonces hay
   2/2 réplicas Ready detrás de un Service, la configuración llega por ConfigMap y las
   credenciales por Secret.
   ▸ Comando:
       kubectl -n inventario get deploy,pods,svc,endpointslices,configmap,secret
   🔎 Pods de la API Ready
       inventario-866ffd969d-d4kh5
       inventario-866ffd969d-hsbzr
   ✓ Deployment inventario: 2/2 réplicas Ready (se esperaban 2/2)
   ✓ Service inventario con 2 endpoints listos (se esperaban 2)
   🔎 envFrom del contenedor api
       {"configMapRef": {"name": "inventario-config"}}
       {"secretRef": {"name": "inventario-db"}}
   ✓ la configuración llega por el ConfigMap inventario-config
   ✓ la contraseña llega por el Secret inventario-db
   ✓ el ConfigMap y el Secret existen en el namespace

━━ Criterio 6
   Dado Floci, cuando se escribe un activo por una réplica y se lee por la otra, entonces
   el dato es el mismo, y al borrar un pod el Service sigue respondiendo y el pod se
   recrea.
   ℹ Cada réplica por su propio port-forward (a un pod, no al Service): A = inventario-866ffd969d-d4kh5, B = inventario-866ffd969d-hsbzr.
   ▸ Comandos:
       kubectl -n inventario port-forward pod/inventario-866ffd969d-d4kh5 :8080
       kubectl -n inventario port-forward pod/inventario-866ffd969d-hsbzr :8080
   🔎 Antes, leído por B (inventario-866ffd969d-hsbzr)
       PL-001-PS-07: operativo desde 2026-12-10T01:37:06Z

   réplica A ▶ POST /activos/actualizaciones-estado
     cambios: [1 elementos: PL-001-PS-07]
   ✓ POST por A → 200 actualizado (en_mantenimiento, 2026-12-10T12:16:47Z)
   🔎 Leído por B
       PL-001-PS-07: en_mantenimiento desde 2026-12-10T12:16:47Z
   ✓ la réplica B ve lo que escribió A: en_mantenimiento

   réplica B ▶ POST /activos/actualizaciones-estado
     cambios: [1 elementos: PL-001-PS-07]
   ✓ POST por B → 200 actualizado (operativo, 2026-12-10T12:16:48Z)
   🔎 Leído por A
       PL-001-PS-07: operativo desde 2026-12-10T12:16:48Z
   ✓ la réplica A ve lo que escribió B: operativo
   ℹ PL-001-PS-07 vuelve a operativo: las dos réplicas comparten el mismo PostgreSQL.
   🔎 Pods antes
       inventario-866ffd969d-d4kh5
       inventario-866ffd969d-hsbzr
   ℹ 60 peticiones por el Service (kubectl proxy) mientras se borra inventario-866ffd969d-d4kh5.
   ▸ Comandos:
       kubectl proxy --port=0
       kubectl -n inventario delete pod inventario-866ffd969d-d4kh5 --wait=false
   🔎 Códigos HTTP durante el borrado
       60 × 200
   ✓ el Service siguió respondiendo: 60/60 con 200
   🔎 Pods después
       inventario-866ffd969d-hsbzr
       inventario-866ffd969d-qpbvq
   ✓ el pod se recreó: 2 réplicas Ready y inventario-866ffd969d-d4kh5 ya no está

════════════════════════════════════════════════════════════════════
  Resumen
════════════════════════════════════════════════════════════════════
  ✓ HU-08 · Criterio 5: Deployment inventario: 2/2 réplicas Ready (se esperaban 2/2)
  ✓ HU-08 · Criterio 5: Service inventario con 2 endpoints listos (se esperaban 2)
  ✓ HU-08 · Criterio 5: la configuración llega por el ConfigMap inventario-config
  ✓ HU-08 · Criterio 5: la contraseña llega por el Secret inventario-db
  ✓ HU-08 · Criterio 5: el ConfigMap y el Secret existen en el namespace
  ✓ HU-08 · Criterio 6: POST por A → 200 actualizado (en_mantenimiento, 2026-12-10T12:16:47Z)
  ✓ HU-08 · Criterio 6: la réplica B ve lo que escribió A: en_mantenimiento
  ✓ HU-08 · Criterio 6: POST por B → 200 actualizado (operativo, 2026-12-10T12:16:48Z)
  ✓ HU-08 · Criterio 6: la réplica A ve lo que escribió B: operativo
  ✓ HU-08 · Criterio 6: el Service siguió respondiendo: 60/60 con 200
  ✓ HU-08 · Criterio 6: el pod se recreó: 2 réplicas Ready y inventario-866ffd969d-d4kh5 ya no está

  Todo salió como se esperaba (11 comprobaciones)
```
