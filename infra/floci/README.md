# Clúster EKS emulado en Floci (T-INV-06)

[Floci](https://github.com/floci-io/floci) emula AWS en `http://localhost:4566`. Su servicio EKS
crea cada clúster como un contenedor k3s con un API server real, así que `aws eks` y `kubectl`
funcionan como en AWS. Todo se crea con código: `compose.yaml` levanta Floci y `terraform/`
crea la red, el IAM y el clúster.

## Requisitos

- Docker en modo root (Floci usa el socket de Docker para arrancar k3s).
- AWS CLI v2 y `kubectl`.
- No hace falta instalar Terraform: los scripts lo ejecutan en el contenedor `hashicorp/terraform:1.17.1`.
- Puertos libres: `4566` (Floci) y `6500` (API server del clúster).

## Uso

```bash
infra/floci/recrear.sh              # todo en un comando: crear.sh + desplegar-app.sh + comprobación
infra/floci/recrear.sh --limpio     # igual, pero antes borra todo (destruir.sh --todo)
```

Paso a paso:

```bash
infra/floci/crear.sh                # Floci + IaC + kubeconfig, y muestra los nodos (≈ 1–2 min)
source infra/floci/entorno.sh       # deja AWS CLI y kubectl apuntando a Floci en esta terminal
kubectl get nodes
infra/floci/desplegar-app.sh        # la API con 2 réplicas y PostgreSQL (ver abajo)
infra/floci/evidencia.sh > infra/floci/EVIDENCIA.md   # evidencia para la entrega
infra/floci/quitar-app.sh           # borra solo el namespace inventario (la API y sus datos)
infra/floci/destruir.sh             # borra el clúster, el IAM y la red
infra/floci/destruir.sh --todo      # además apaga Floci y borra sus datos
```

`crear.sh` es idempotente: si el clúster ya existe, solo comprueba el estado.

## Qué crea

| Recurso | Archivo | Detalle |
|---|---|---|
| VPC y 2 subredes | `terraform/red.tf` | `10.40.0.0/16`, en `us-east-1a` y `us-east-1b` (EKS exige dos zonas) |
| Rol del clúster | `terraform/iam.tf` | Solo `eks.amazonaws.com` puede asumirlo; solo tiene `AmazonEKSClusterPolicy` |
| Usuario de despliegue | `terraform/iam.tf` | Solo `eks:DescribeCluster` sobre este clúster; su clave firma los tokens de `kubectl` |
| Clúster `voltrix-inventario` | `terraform/eks.tf` | Kubernetes 1.33 (Floci usa `rancher/k3s:v1.33.1-k3s1`) |

## Decisiones y particularidades de Floci

- **Estado persistente.** La imagen de Floci guarda todo en memoria por defecto. `compose.yaml`
  activa `FLOCI_STORAGE_MODE=persistent` para que el IAM y el clúster sobrevivan a un reinicio,
  y Floci vuelve a adoptar el contenedor k3s.
- **Autenticación de `kubectl`.** Floci rechaza a propósito el par público `test`/`test` en EKS
  porque el token da acceso de administrador. Por eso Terraform crea una clave IAM para el
  usuario de despliegue y `crear.sh` la guarda en `infra/floci/credenciales` (perfil
  `inventario-despliegue`). Ese archivo, el `kubeconfig` y el estado de Terraform no se versionan.
- **El 409 en la primera creación.** Floci tarda en responder el primer `CreateCluster` mientras
  arranca k3s. El SDK reintenta con el mismo `clientRequestToken`, Floci contesta
  `409 ResourceInUseException` y el clúster sí queda creado. `crear.sh` lo detecta, importa el
  clúster al estado de Terraform y completa el `apply`.
- **Kubeconfig propio.** Se escribe en `infra/floci/kubeconfig` (contexto `floci-inventario`) para
  no tocar `~/.kube/config`.
- **Almacenamiento.** Se conserva el provisionador `local-path` de k3s para el PVC de PostgreSQL de
  los manifiestos (T-INV-07).

## Desplegar la API con 2 réplicas (T-INV-07)

Los manifiestos están en [`deploy/kubernetes/`](../../deploy/kubernetes) y traducen
`docker-compose.yaml` (el despliegue de la EC2) a Kubernetes, en el namespace `inventario`:

| Archivo | Qué crea | Equivale en el compose a |
|---|---|---|
| `00-namespace.yaml` | Namespace `inventario` | La red `inventario` |
| `10-configmap.yaml` | ConfigMap `inventario-config`: `PG*` no secretos, `DB_MAX_CONEXIONES`, `WORKERS`, `ADMISION_MAX_CONCURRENTES`, `LOG_NIVEL`, `PUERTO` | `environment` de `api` |
| `secret.example.yaml` | Ejemplo sin valores del Secret `inventario-db` (`PGPASSWORD`). **No se aplica**: lo crea el script | `POSTGRES_PASSWORD` del `.env` |
| `20-postgres.yaml` | StatefulSet `postgres` (1 réplica, `postgres:16-alpine`, `shared_buffers=32MB`, `max_connections=10`, 256 Mi), PVC de 1 Gi (`local-path`) y Service headless `postgres` | Servicio `db` y volumen `pgdata` |
| `30-api.yaml` | Deployment `inventario` (**2 réplicas**, 128 Mi, usuario 65532) y Service ClusterIP `inventario:8080` | Servicio `api` |

```bash
infra/floci/desplegar-app.sh        # crea el Secret si falta, aplica los manifiestos y espera los rollouts
IMAGEN_API=ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:<commit> infra/floci/desplegar-app.sh

infra/floci/abrir-api.sh             # kubectl proxy en :18096; imprime la URL de la API

# en otra terminal
export DEMO_URL=http://localhost:18096/api/v1/namespaces/inventario/services/inventario:8080/proxy
curl $DEMO_URL/health
curl "$DEMO_URL/activos?limit=1"
python -m scripts.demo.criterios --hu 02 --sin-parar-bd
```

`desplegar-app.sh` es idempotente: aplica los manifiestos con *server-side apply* y, si no hay
cambios, no reinicia nada. La imagen es la pública de GHCR fijada por el SHA de `main`; con
`IMAGEN_API` se despliega otra sin editar `30-api.yaml`.

Decisiones:

- **El Secret no se versiona.** La primera vez el script crea `inventario-db` con una contraseña
  aleatoria y después la conserva, porque PostgreSQL guarda la contraseña con la que se
  inicializó el volumen. Por eso el script aplica solo los manifiestos numerados (`NN-*.yaml`)
  y no `secret.example.yaml`.
- **Espera a PostgreSQL.** La API termina con error si la base aún no acepta conexiones al
  arrancar. Cada pod tiene un `initContainer` (`esperar-postgres`) que repite `pg_isready` hasta
  que la base responde, así los pods no entran en `CrashLoopBackOff`. Las 2 réplicas pueden
  arrancar a la vez: las migraciones usan `pg_advisory_xact_lock` y solo una las aplica.
- **Presupuesto de conexiones.** PostgreSQL admite 10 conexiones y cada réplica abre hasta
  `DB_MAX_CONEXIONES=4`: 2 × 4 = 8. Por eso la actualización del Deployment usa `maxSurge: 0`
  (nunca 3 pods a la vez) y `maxUnavailable: 1` (siempre atiende una réplica).
- **Sondas.** `readinessProbe` sobre `/health`: si PostgreSQL cae, `/health` da 503 y el Service
  deja de enviar tráfico a esa réplica hasta que la base vuelve, sin reiniciarla. La
  `livenessProbe` también usa `/health`, pero con 2 minutos de margen para que una caída breve de
  la base no reinicie las réplicas.
- **Persistencia.** El pod `postgres-0` siempre vuelve a montar el PVC `data-postgres-0`: si se
  borra, el catálogo sigue ahí. `quitar-app.sh` sí borra el PVC (y con él los datos).
- **`kubectl proxy` en vez de `port-forward`.** `kubectl port-forward svc/inventario` elige una
  sola réplica y se corta si ese pod se reemplaza. `abrir-api.sh` usa `kubectl proxy`: cada
  petición pasa por el API server al Service, que elige una réplica lista. Probado borrando un
  pod en medio de 100 peticiones (una cada 0,2 s): las 100 respondieron 200, y las demos HU-01 y
  HU-02 pasan igual por esa URL. El reparto entre réplicas también se ve desde dentro del
  clúster, como hace `evidencia.sh` con un pod temporal de `curlimages/curl`.
