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
| 7 | README de `infra/` reproducible y sin secretos en git | ✓ 09/12/2026: Floci recreado desde cero por otro integrante (Calvo) con un clon limpio y un solo comando, `--hu 08 --floci` en ✓; ningún secreto versionado ni en el historial ✓. La EC2 en otra cuenta no se probó (no hay otra cuenta) | [Recreación por otro integrante](#recreación-en-limpio-por-otro-integrante--09122026) + [README, sección 2](README.md#2-recreación-en-limpio) + revisión de secretos (abajo) |

## Decisiones

- **La EC2 se pasó al IaC el 03/12/2026.** La primera se había creado a mano en la consola
  (`m7i-flex.large` de 8 GiB, sin swap), así que no cumplía «1 GiB» ni era reproducible. Se creó
  la pila `voltrix-inventario` (`t3.micro`) en paralelo, se copió la base con `pg_dump` (con los
  estados que habían cambiado los consumidores) y la pila adoptó la IP elástica publicada
  (`IpElasticaExistente`), así que la URL y la IP no cambiaron para nadie. La API estuvo sin
  responder 38 s + 12 s. La instancia vieja quedó detenida (no terminada) para poder volver
  atrás. Procedimiento: [README, sección 7](README.md#7-pasar-una-ec2-hecha-a-mano-a-la-pila-sin-cortar-el-servicio).
- **Puerto de la API en EC2: 7060.** Es el de la URL publicada en el Directorio
  (`http://inventario-voltrix.duckdns.org:7060`). Antes estaba fijado a mano en la instancia y
  la plantilla decía 8080; ahora es el parámetro `ApiPuerto` de
  [`ec2/parametros.env`](ec2/parametros.env), así que el IaC reproduce lo que está desplegado.
- **Recrear la EC2 en otra cuenta sin tocar el CD (`--sin-cd`).** El modo normal de
  `desplegar.sh` carga los secretos del CD en el repositorio: si un tercero lo corriera con su
  cuenta, el siguiente merge a `main` desplegaría en su EC2. Con `--sin-cd` no usa GitHub: copia
  el compose por SSH y levanta la imagen fijada en `deploy/kubernetes/30-api.yaml`, la misma que
  usa Floci. La IP publicada (`IpElasticaExistente`) solo existe en nuestra cuenta: el script la
  ignora si AWS responde `InvalidAllocationID.NotFound` y se detiene ante cualquier otro error,
  para que un fallo de permisos nunca haga que la pila del equipo suelte la IP publicada.
- **Puerto 22 abierto:** lo usa el CD (GitHub Actions) para desplegar y solo entra con la llave
  privada. PostgreSQL no se publica. Pendiente de confirmar con el docente; si exige «solo el
  puerto de la API», el CD pasa a SSM Session Manager en la entrega final.

## Recreación en limpio por otro integrante · 09/12/2026

La hizo Sebastián Calvo (no es el autor del IaC), siguiendo la [sección 2 del README](README.md#2-recreación-en-limpio)
como lo haría un tercero: un clon nuevo de `main` (`41223cc`) en una carpeta vacía, sin estado
de Terraform, sin `credenciales` y sin `kubeconfig`. Antes se borró el Floci que había
(`infra/floci/destruir.sh --todo`, 69 s), así que no quedó nada del clúster anterior.
Máquina: Linux 7.3.6 (Arch), Docker 29.10.1, AWS CLI 2.37.9, kubectl 1.37.2.

```text
$ git clone --branch main https://github.com/infraestructuras-voltrix/Voltrix-Inventario.git && cd Voltrix-Inventario
$ IMAGEN_API=ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:41223cc544b826c1a8d63739af032bf3c1377316 infra/floci/recrear.sh
==> Levantando Floci en http://localhost:4566
==> Aplicando la IaC (Terraform hashicorp/terraform:1.17.1)
Error: creating EKS Cluster (voltrix-inventario): ... 409 ... ResourceInUseException   ← el 409 conocido de Floci
==> El clúster ya existe en Floci; importándolo al estado de Terraform                ← crear.sh lo resuelve solo
Import successful!
Apply complete! Resources: 1 added, 0 changed, 0 destroyed.
==> Esperando a que el clúster voltrix-inventario esté ACTIVE
==> Guardando la clave del usuario de despliegue (perfil inventario-despliegue)
==> Generando el kubeconfig en <clon>/infra/floci/kubeconfig (contexto floci-inventario)
==> Nodos del clúster
i-e4b0f81dfda73006a.ec2.internal   Ready    control-plane,master   39s   v1.33.1+k3s1
==> Namespace inventario
==> Secret inventario-db
==> Manifiestos de deploy/kubernetes (imagen de la API: ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:41223cc…)
==> Esperando a PostgreSQL
==> Esperando a la API (2 réplicas)
==> Comprobando el despliegue
API: 2/2 réplicas Ready
Service inventario: 2 endpoints listos
/health por el Service: {"estado":"disponible","baseDatos":"ok","version":"41223cc544b826c1a8d63739af032bf3c1377316","tiempoActivoSeg":1}

Listo en 84 s (clúster 64 s, aplicación 19 s).
```

Un solo comando, sin editar archivos ni pasos manuales. Después, desde el mismo clon:

```text
$ python -m scripts.demo.criterios --hu 08 --floci --solo 5,6,7 --rapido --sin-color
  Resumen
════════════════════════════════════════════════════════════════════
  ✓ HU-08 · Criterio 5: Deployment inventario: 2/2 réplicas Ready (se esperaban 2/2)
  ✓ HU-08 · Criterio 5: Service inventario con 2 endpoints listos (se esperaban 2)
  ✓ HU-08 · Criterio 5: la configuración llega por el ConfigMap inventario-config
  ✓ HU-08 · Criterio 5: la contraseña llega por el Secret inventario-db
  ✓ HU-08 · Criterio 5: el ConfigMap y el Secret existen en el namespace
  ✓ HU-08 · Criterio 6: POST por A → 200 actualizado (en_mantenimiento, 2026-12-10T01:37:05Z)
  ✓ HU-08 · Criterio 6: la réplica B ve lo que escribió A: en_mantenimiento
  ✓ HU-08 · Criterio 6: POST por B → 200 actualizado (operativo, 2026-12-10T01:37:06Z)
  ✓ HU-08 · Criterio 6: la réplica A ve lo que escribió B: operativo
  ✓ HU-08 · Criterio 6: el Service siguió respondiendo: 60/60 con 200
  ✓ HU-08 · Criterio 6: el pod se recreó: 2 réplicas Ready y inventario-f57b88c69-bddbl ya no está
  ✓ HU-08 · Criterio 7: existe infra/README.md
  ✓ HU-08 · Criterio 7: el README trae la recreación en limpio: Floci con recrear.sh y EC2 con desplegar.sh --sin-cd
  ✓ HU-08 · Criterio 7: scripts de recreación ejecutables: infra/floci/recrear.sh, infra/ec2/desplegar.sh
  ✓ HU-08 · Criterio 7: ningún secreto versionado
  ○ HU-08 · Criterio 7: otra persona siguió el README de punta a punta (omitido: se comprueba a mano)

  Todo salió como se esperaba (15 comprobaciones, 1 omitidas)
```

El catálogo quedó con la semilla completa (80 plantas, 1270 activos) y
`criterios --hu 06 --floci` también pasa sobre este clúster ([floci/EVIDENCIA.md](floci/EVIDENCIA.md)).
La EC2 no se recreó en otra cuenta: no tenemos una cuenta de AWS aparte. La pila de la EC2
del equipo sí se creó con el IaC el 03/12/2026 (sección siguiente y [ec2/EVIDENCIA.md](ec2/EVIDENCIA.md)).

## Recreación en limpio de Floci · 03/12/2026

Siguiendo la [sección 2 del README](README.md#2-recreación-en-limpio) en una máquina del equipo,
con Floci borrado antes (`--limpio`: clúster, IAM, VPC, Floci y sus volúmenes):

```text
$ infra/floci/recrear.sh --limpio
==> Borrando la instalación anterior (destruir.sh --todo)
==> Levantando Floci en http://localhost:4566
==> Aplicando la IaC (Terraform hashicorp/terraform:1.17.1)
Error: creating EKS Cluster (voltrix-inventario): ... 409 ... ResourceInUseException   ← el 409 conocido de Floci
==> El clúster ya existe en Floci; importándolo al estado de Terraform                ← crear.sh lo resuelve solo
...
==> Comprobando el despliegue
API: 2/2 réplicas Ready
Service inventario: 2 endpoints listos
/health por el Service: {"estado":"disponible","baseDatos":"ok","version":"47cf254d4005f69a5c7991b95164374d6d218c92","tiempoActivoSeg":2}

Listo en 179 s (clúster 145 s, aplicación 32 s).

$ python -m scripts.demo.criterios --hu 08 --floci --solo 5,6,7 --rapido --sin-color
  ✓ HU-08 · Criterio 5: Deployment inventario: 2/2 réplicas Ready (se esperaban 2/2)
  ✓ HU-08 · Criterio 5: Service inventario con 2 endpoints listos (se esperaban 2)
  ✓ HU-08 · Criterio 5: la configuración llega por el ConfigMap inventario-config
  ✓ HU-08 · Criterio 5: la contraseña llega por el Secret inventario-db
  ✓ HU-08 · Criterio 5: el ConfigMap y el Secret existen en el namespace
  ✓ HU-08 · Criterio 6: POST por A → 200 actualizado (en_mantenimiento, 2026-12-03T23:08:10Z)
  ✓ HU-08 · Criterio 6: la réplica B ve lo que escribió A: en_mantenimiento
  ✓ HU-08 · Criterio 6: POST por B → 200 actualizado (operativo, 2026-12-03T23:08:11Z)
  ✓ HU-08 · Criterio 6: la réplica A ve lo que escribió B: operativo
  ✓ HU-08 · Criterio 6: el Service siguió respondiendo: 60/60 con 200
  ✓ HU-08 · Criterio 6: el pod se recreó: 2 réplicas Ready y inventario-76694669f7-klpzm ya no está
  ✓ HU-08 · Criterio 7: existe infra/README.md
  ✓ HU-08 · Criterio 7: el README trae la recreación en limpio: Floci con recrear.sh y EC2 con desplegar.sh --sin-cd
  ✓ HU-08 · Criterio 7: scripts de recreación ejecutables: infra/floci/recrear.sh, infra/ec2/desplegar.sh
  ✓ HU-08 · Criterio 7: ningún secreto versionado
  ○ HU-08 · Criterio 7: otra persona siguió el README de punta a punta (omitido: se comprueba a mano)
  Todo salió como se esperaba (15 comprobaciones, 1 omitidas)
```

Persistencia al borrar el pod de PostgreSQL: el activo conserva la marca que dejó la demo
(`23:08:11Z`), así que los datos vienen del PVC `data-postgres-0` y no de una semilla nueva:

```text
antes:   {"id":"PL-001-PS-07",...,"estado":"operativo",...,"actualizadoEn":"2026-12-03T23:08:11Z"}
$ kubectl delete pod postgres-0 -n inventario && kubectl rollout status statefulset/postgres -n inventario
health:  {"estado":"disponible","baseDatos":"ok",...,"tiempoActivoSeg":90}     ← la API no se reinició
después: {"id":"PL-001-PS-07",...,"estado":"operativo",...,"actualizadoEn":"2026-12-03T23:08:11Z"}
```

En el ensayo apareció un fallo de la guía, ya corregido: `source infra/floci/entorno.sh` no
funcionaba en zsh (el shell por defecto de macOS), porque `BASH_SOURCE` no existe ahí y
`kubectl` quedaba sin el kubeconfig del clúster. Ahora `entorno.sh` funciona con bash y con zsh.

La EC2 con `--sin-cd` se probó con la AWS CLI y SSH simulados: otra cuenta (la IP publicada no
existe → la pila crea la suya), la cuenta del equipo (conserva el `eipalloc`), un error de
permisos al consultar la IP (se detiene sin tocar la pila) y un tag inexistente en GHCR (falla
antes de crear nada). Falta la corrida real en otra cuenta (prueba en limpio por otra persona).

## `desplegar.sh` modificado, en la cuenta del equipo · 03/12/2026

Solo la vista previa, sin ejecutar (correrlo entero relanzaría el CD y borraría los logs de
consumo). El cambio no toca la pila de producción:

```text
$ aws cloudformation deploy ... --no-execute-changeset     # mismos parámetros que calcula desplegar.sh
    InstanceType=t3.micro
    ApiPuerto=7060
    ApiClientCidr=0.0.0.0/0
    SshClientCidr=0.0.0.0/0
    IpElasticaExistente=eipalloc-07bca7881368ccaaa          ← existe en la cuenta: se conserva la IP publicada
    VpcId=vpc-0185dd8e26eed024e
    PublicSubnet=subnet-051bf596a4d2e1186
No changes to deploy. Stack voltrix-inventario is up to date
```

## Revisión de secretos · 03/12/2026

| Comprobación | Resultado |
|---|---|
| `git ls-files \| grep -E '(^\|/)\.env$\|credenciales$\|kubeconfig$\|\.tfstate\|\.pem$'` | vacío |
| Los mismos nombres en **todo el historial** (`git log --all --diff-filter=A --name-only`) | vacío: nunca se versionaron |
| `git grep -n -I -i -E '(password\|passwd\|contrase(n\|ñ)a\|secret\|AKIA[0-9A-Z]{16}\|BEGIN [A-Z ]*PRIVATE KEY\|aws_secret_access_key)\s*[:=]\s*\S'` | 11 coincidencias, ningún valor real: referencias (`${{ secrets.GITHUB_TOKEN }}`, `${POSTGRES_PASSWORD:?…}`), generación aleatoria (`openssl rand`, `/dev/urandom`), plantillas (`<contraseña>` en `secret.example.yaml`), la longitud del Secret en la evidencia, el par público `test`/`test` de Floci y el PostgreSQL desechable `bench` del benchmark |
| Contenido con forma de secreto en todo el historial (`AKIA…`, `-----BEGIN … PRIVATE KEY`, `ghp_…`, `github_pat_…`) | 0 coincidencias |
| `.gitignore` | `.env`, `*.pem`, `*.tfstate*` en la raíz (agregados `*.pem` y `*.tfstate*`, que antes solo se ignoraban dentro de `infra/floci/`); `kubeconfig`, `credenciales` y el estado de Terraform en `infra/floci/.gitignore` |
| Semgrep `p/secrets` | corre en cada PR a `develop` ([`ci.yml`](../.github/workflows/ci.yml), job *seguridad*) y bloquea el merge si encuentra algo |

Dónde vive cada secreto: [README, sección 6](README.md#6-dónde-vive-cada-secreto-ninguno-está-en-git).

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
