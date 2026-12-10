# Infraestructura de Inventario: EC2 y Floci

Cómo recrear desde cero los dos entornos de Inventario **solo con el IaC de este repositorio**,
sin pasos en la consola de AWS ni secretos en git (HU-INV-08, criterio 7):

| Entorno | Para qué | IaC | Detalle |
|---|---|---|---|
| **EC2** (AWS real) | La URL que consumen los demás equipos | CloudFormation: [`ec2/inventario.yaml`](ec2/inventario.yaml) + [`ec2/desplegar.sh`](ec2/desplegar.sh) | [README raíz, sección 8](../README.md#8-cicd-y-despliegue) |
| **Floci** (EKS emulado, local) | Orquestación con 2 réplicas | Terraform: [`floci/terraform/`](floci/terraform/) + manifiestos [`../deploy/kubernetes/`](../deploy/kubernetes/), en un comando con [`floci/recrear.sh`](floci/recrear.sh) | [`floci/README.md`](floci/README.md) |

Evidencia de cada criterio: [`EVIDENCIA.md`](EVIDENCIA.md). Quien recrea todo desde cero sigue
las secciones 1 y 2; el resto es la referencia de cada entorno.

## 1. Prerrequisitos

| Herramienta | EC2 en otra cuenta (`--sin-cd`) | EC2 del equipo (con CD) | Floci |
|---|:-:|:-:|:-:|
| `git` | ✓ | ✓ | ✓ |
| AWS CLI v2 | ✓ con credenciales de **su** cuenta (`aws configure`) | ✓ con las de la cuenta del equipo | ✓ (contra Floci, sin cuenta real) |
| GitHub CLI `gh`, autenticada como **administrador** del repositorio | | ✓ (carga los secretos del CD) | |
| `ssh` y `curl` | ✓ | ✓ | `curl` |
| Docker en **modo root** | | | ✓ (Floci arranca k3s con el socket de Docker) |
| `kubectl` | | | ✓ |
| Puertos libres `4566` y `6500` | | | ✓ |
| Python 3.12 + `pip install -r scripts/demo/requirements.txt` | demo | demo | demo |

No hace falta instalar Terraform: los scripts lo ejecutan en el contenedor `hashicorp/terraform`.
En Windows, todo desde WSL o Git Bash.

Antes de crear la EC2: comprobar en la cuenta la fecha de creación y el plan, y que `t3.micro`
(o `t2.micro`) sea elegible en la región ([`ec2/parametros.env`](ec2/parametros.env), `InstanceType`).

## 2. Recreación en limpio

Para un tercero en **su** máquina y **su** cuenta de AWS, sin consola web, sin pasos manuales y
sin ningún secreto del equipo. Todo se ejecuta desde la raíz del repositorio.

**Clonar:**

```bash
git clone https://github.com/infraestructuras-voltrix/Voltrix-Inventario.git
cd Voltrix-Inventario
python3 -m venv .venv && . .venv/bin/activate && pip install -r scripts/demo/requirements.txt   # solo para la demo
```

**Floci, un comando** (local, no cuesta nada):

```bash
infra/floci/recrear.sh
```

Levanta Floci, aplica el Terraform (VPC, IAM mínimo y clúster EKS), despliega PostgreSQL y la API
con 2 réplicas, espera a que estén Ready y prueba `/health` por el Service. Es idempotente: si
algo se corta, se vuelve a ejecutar. `infra/floci/recrear.sh --limpio` borra antes todo lo de
Floci (también sus datos) para ensayar desde cero.

**EC2, un comando** (en una cuenta de AWS propia; crea recursos que pueden costar):

```bash
infra/ec2/desplegar.sh --sin-cd
AWS_REGION=us-east-1 infra/ec2/desplegar.sh --sin-cd     # otra región
```

Crea la pila `voltrix-inventario` (instancia de 1 GiB con swap de 1 GiB, IP elástica propia,
grupo de seguridad y llave SSH), copia `docker-compose.yaml` por SSH, levanta la imagen pública
de GHCR que fija [`deploy/kubernetes/30-api.yaml`](../deploy/kubernetes/30-api.yaml) (la misma de
Floci; otra con `API_TAG=<commit de main>`) y comprueba `/health` desde fuera. **No usa GitHub ni
toca el CD del equipo.** El `IpElasticaExistente` de `parametros.env` (la IP publicada del equipo)
no existe en otra cuenta: el script lo detecta y crea una IP nueva. No hace falta editar nada.

> **Sin `--sin-cd` solo en la cuenta del equipo.** El modo normal carga los secretos del CD
> (`EC2_HOST`, `EC2_LLAVE_SSH`…) en el repositorio: corrido desde otra cuenta, el próximo merge a
> `main` desplegaría en esa EC2 en vez de la de producción.

**Comprobar** (la URL de la EC2 la imprime `desplegar.sh` al terminar):

```bash
URL=http://<IP>:7060
curl -s -H "X-Equipo-Consumidor: equipo-1" $URL/health        # estado disponible, baseDatos ok
python -m scripts.demo.criterios --hu 08 --url $URL --solo 1,2,3,7 --rapido
python -m scripts.demo.criterios --hu 08 --floci --solo 5,6 --rapido   # 2/2 Ready, escritura entre réplicas, borrado de un pod
```

Persistencia en la EC2 al reiniciar los contenedores (los datos viven en el volumen
`voltrix-inventario_pgdata`). La llave SSH se baja de SSM (`desplegar.sh` imprime el comando) y
se guarda **fuera del repositorio**:

```bash
IP=<IP>; URL=http://$IP:7060
aws ssm get-parameter --name /ec2/keypair/<LlaveId> --with-decryption \
  --query Parameter.Value --output text > ~/inventario-prueba.pem && chmod 600 ~/inventario-prueba.pem
curl -s -X POST $URL/activos/actualizaciones-estado -H 'Content-Type: application/json' -H 'X-Equipo-Consumidor: equipo-1' \
  -d "{\"cambios\":[{\"id\":\"PL-001-PS-07\",\"estado\":\"en_mantenimiento\",\"actualizadoEn\":\"$(date -u +%FT%TZ)\"}]}"; echo
ssh -i ~/inventario-prueba.pem ubuntu@$IP 'cd voltrix-inventario && docker compose restart && docker compose ps'
curl -s --retry 10 --retry-all-errors --retry-delay 3 -H 'X-Equipo-Consumidor: equipo-1' $URL/activos/PL-001-PS-07; echo
# → "estado":"en_mantenimiento" con la misma "actualizadoEn" del POST: el dato sobrevivió
```

Persistencia en Floci al borrar el pod de PostgreSQL (los datos viven en el PVC `data-postgres-0`):

```bash
source infra/floci/entorno.sh
P=/api/v1/namespaces/inventario/services/inventario:8080/proxy
kubectl get --raw $P/activos/PL-001-PS-07; echo     # "actualizadoEn" es la marca que dejó la demo
kubectl delete pod postgres-0 -n inventario
kubectl rollout status statefulset/postgres -n inventario
kubectl get --raw $P/health; echo                   # baseDatos ok (la API se reconecta sola)
kubectl get --raw $P/activos/PL-001-PS-07; echo     # misma marca: los datos sobrevivieron
```

**Destruir:**

```bash
infra/floci/destruir.sh --todo                       # Floci: clúster, IAM, VPC, Floci y sus volúmenes
aws cloudformation delete-stack --stack-name voltrix-inventario
aws cloudformation wait stack-delete-complete --stack-name voltrix-inventario
rm -f ~/inventario-prueba.pem
```

Borrar la pila elimina la instancia, la IP elástica que creó, la llave SSH (y su parámetro en
SSM) y el grupo de seguridad: no queda nada facturable.

**Tiempos de referencia** (una máquina del equipo):

| Paso | Tiempo |
|---|---|
| `infra/floci/recrear.sh --limpio` (imágenes de Floci y k3s ya descargadas; la de la API, no) | ≈ 3 min (179 s: clúster 145 s, aplicación 32 s) |
| `infra/ec2/desplegar.sh --sin-cd` | por medir en la prueba en limpio |

## 3. EC2 del equipo (con CD)

```bash
infra/ec2/desplegar.sh                         # región de la AWS CLI
AWS_REGION=us-east-2 infra/ec2/desplegar.sh    # otra región
```

Solo con las credenciales de la cuenta del equipo (en otra cuenta: `--sin-cd`, sección 2). Un
solo comando: crea o actualiza la pila `voltrix-inventario` (instancia de 1 GiB con swap de
1 GiB, IP elástica, grupo de seguridad, llave SSH del CD), espera el arranque, carga los secretos
`EC2_HOST`, `EC2_USUARIO` y `EC2_LLAVE_SSH` en GitHub y lanza el workflow CD, que descarga la
imagen pública de GHCR y levanta API + PostgreSQL con `docker-compose.yaml`.

Parámetros en [`ec2/parametros.env`](ec2/parametros.env):

| Parámetro | Valor | Por qué |
|---|---|---|
| `InstanceType` | `t3.micro` | 1 GiB, elegible en la capa gratuita |
| `ApiPuerto` | `7060` | Puerto público de la API, el de la URL del Directorio. El contenedor escucha en el 8080; el compose lo publica en este puerto (`API_PUERTO_HOST` del `.env`) |
| `ApiClientCidr` | `0.0.0.0/0` | Los demás equipos consumen desde sus propias EC2 |
| `SshClientCidr` | `0.0.0.0/0` | Los runners de GitHub no tienen IP fija; el acceso exige la llave privada |
| `IpElasticaExistente` | `eipalloc-…` (la IP publicada) | Con un `eipalloc-…` la pila usa esa IP ya existente en lugar de crear otra (ver sección 7). Si no existe en la cuenta y región, `desplegar.sh` avisa y la pila crea su propia IP. Vacío: siempre crea una |
| `VpcId`, `PublicSubnet` | vacíos | La VPC por defecto y una subred donde exista `InstanceType` |

Por variables de entorno de `desplegar.sh`:

| Variable | Por defecto | Para qué |
|---|---|---|
| `AWS_REGION` | la de la AWS CLI (`aws configure`) | Región de la pila. El equipo usa `us-east-2` |
| `PILA` | `voltrix-inventario` | Nombre de la pila (otra pila en la misma cuenta, p. ej. para una prueba) |
| `API_TAG` (solo `--sin-cd`) | el SHA fijado en `deploy/kubernetes/30-api.yaml` | Versión de la imagen: el commit de `main` publicado en GHCR. Con CD, la decide `cd.yml` (`github.sha` del push a `main`) |
| `API_IMAGEN` (solo `--sin-cd`) | `ghcr.io/infraestructuras-voltrix/voltrix-inventario-api` | Imagen pública de GHCR |
| `REEMPLAZAR=1` (solo `--sin-cd`) | | Cambiar la versión de una API que ya corre en esa EC2 |
| `REPOSITORIO` (solo con CD) | el del clon (`gh repo view`) | Repositorio al que se cargan los secretos del CD |

La AMI es la Ubuntu 24.04 vigente que publica Canonical en SSM (`UbuntuImage`, `…/stable/current`):
una pila nueva arranca con los parches del día. Lo que corre el servicio no depende de la AMI: la
API va fijada por SHA y PostgreSQL por `16-alpine`; Docker y compose salen de los paquetes de
Ubuntu 24.04.

**Puertos abiertos:** solo el de la API (`ApiPuerto`) y el **22**, que usa el CD para desplegar
(solo con llave, sin contraseña). PostgreSQL (5432) **no se publica**: vive en la red interna
del compose. Si el docente exige literalmente «solo el puerto de la API», la alternativa es
desplegar por SSM Session Manager en lugar de SSH (cambia `cd.yml`, el IAM de la instancia y los
secretos), prevista para la entrega final.

> **Ojo con la pila en vivo.** `desplegar.sh` es idempotente, pero si cambia algo del arranque de
> la instancia (por ejemplo `ApiPuerto`) CloudFormation la detiene y la vuelve a iniciar. Y cada
> merge a `main` recrea el contenedor de la API, lo que borra sus logs, que son la evidencia de
> consumo de T-INV-11. Coordinar antes con el equipo.

**Comprobar:**

```bash
URL=http://inventario-voltrix.duckdns.org:7060
curl -s -H "X-Equipo-Consumidor: equipo-1" $URL/health
python -m scripts.demo.criterios --hu 08 --url $URL --ssh ubuntu@inventario-voltrix.duckdns.org --ssh-llave <llave>
infra/ec2/evidencia.sh > infra/ec2/EVIDENCIA.md    # AWS CLI + SSH, solo lectura
```

Usar siempre `X-Equipo-Consumidor: equipo-1` en nuestras pruebas, para no confundirlas con el
consumo real de otros equipos.

**Destruir** (borra también el catálogo, que vive en el disco de la instancia; **preguntar antes**):
`aws cloudformation delete-stack --stack-name voltrix-inventario`.

## 4. Floci

`infra/floci/recrear.sh` hace los tres primeros pasos y la comprobación. Por separado:

```bash
infra/floci/crear.sh                 # Floci + VPC, IAM mínimo y clúster EKS con Terraform
source infra/floci/entorno.sh        # kubectl y aws apuntan a Floci en esta terminal
infra/floci/desplegar-app.sh         # namespace, Secret, ConfigMap, PostgreSQL y API (2 réplicas)
kubectl get pods,svc,endpointslices,configmap,secret,pvc -n inventario
infra/floci/abrir-api.sh             # API en http://localhost:18096/... (kubectl proxy)
```

**Comprobar** (desde la raíz del repo, en cualquier terminal: si no se cargó `infra/floci/entorno.sh`,
la demo carga ese entorno sola, y abre su propio `kubectl proxy`, así que no hace falta `abrir-api.sh`):

```bash
python -m scripts.demo.criterios --hu 08 --floci --solo 5,6   # 2/2 Ready, envFrom, escritura entre réplicas, borrado de un pod
python -m scripts.demo.criterios --hu 06 --floci              # mismo lote con 1 y 4 workers, carrera entre las 2 réplicas
infra/floci/evidencia.sh > infra/floci/EVIDENCIA.md
```

El criterio 6 de la demo **cambia cosas en el clúster**: escribe el estado de `PL-001-PS-07` por
una réplica y lo lee por la otra (y luego al revés, así el activo queda como estaba), y borra un
pod de la API para ver que el Service sigue respondiendo y el pod se recrea. Con
`--sin-borrar-pod` se salta el borrado.

**Destruir:** `infra/floci/quitar-app.sh` (solo la API), `infra/floci/destruir.sh` (clúster, IAM y
VPC) o `infra/floci/destruir.sh --todo` (además Floci y sus volúmenes).

## 5. Si cambia la URL de la EC2

Gracias a la IP elástica, la URL solo cambia si se recrea la pila. Si pasa, **el mismo día**:

1. Apuntar `inventario-voltrix.duckdns.org` a la IP nueva (salida `PublicIp` de la pila; la
   imprime `desplegar.sh` al terminar). Así la URL publicada se mantiene.
2. Actualizar la fila de Inventario en el **Directorio de servicios**: URL base, contrato
   (`/openapi.yaml`), `/health` y fecha de actualización.
3. Avisar en el canal del curso a los equipos que consumen Inventario (2, 4, 5 y 6).

## 6. Dónde vive cada secreto (ninguno está en git)

| Secreto | Dónde | Quién lo crea |
|---|---|---|
| Llave SSH del CD | SSM Parameter Store `/ec2/keypair/<LlaveId>` y secreto `EC2_LLAVE_SSH` de GitHub | CloudFormation y `desplegar.sh` |
| `EC2_HOST`, `EC2_USUARIO` | Secretos de GitHub Actions | `desplegar.sh` |
| Contraseña de PostgreSQL (EC2) | `~/voltrix-inventario/.env` en la instancia (`umask 077`) | UserData de la plantilla, con `openssl rand` |
| Contraseña de PostgreSQL (Floci) | Secret `inventario-db` de Kubernetes | `desplegar-app.sh`; [`secret.example.yaml`](../deploy/kubernetes/secret.example.yaml) solo documenta la forma |
| Clave IAM de despliegue de Floci | `infra/floci/credenciales` (ignorado por git) | `crear.sh`, salida de Terraform |
| Estado de Terraform y kubeconfig | `infra/floci/terraform/terraform.tfstate*`, `infra/floci/kubeconfig` (ignorados) | Terraform y `crear.sh` |

Con `--sin-cd` no se crea ningún secreto en GitHub: la llave SSH queda solo en SSM de la cuenta
de quien recrea, y la contraseña de PostgreSQL solo en el `.env` de su instancia. Si se baja la
llave para entrar por SSH, guardarla fuera del repositorio (`*.pem` está en `.gitignore` por si
acaso).

Comprobación (debe salir vacío):

```bash
git ls-files | grep -E '(^|/)\.env$|credenciales$|kubeconfig$|\.tfstate|\.pem$'
```

## 7. Pasar una EC2 hecha a mano a la pila sin cortar el servicio

Así se pasó el 03/12/2026 la primera EC2 (creada en la consola: `m7i-flex.large` de 8 GiB, sin
swap ni IaC) a esta plantilla, conservando la IP `3.133.178.48` que usan los equipos
consumidores. La API estuvo sin responder 38 s en el corte y 12 s al adoptar la IP.

1. **Instancia nueva en paralelo:** `infra/ec2/desplegar.sh` con `IpElasticaExistente` vacío.
   Crea la pila con una IP temporal, carga los secretos del CD y el CD despliega la API ahí; la
   instancia vieja sigue atendiendo. Comprobar con la IP temporal `/health`, el total de activos,
   swap y límites (`evidencia.sh`, demo `--hu 08 --ssh`).
2. **Corte de datos e IP** (la API vieja queda detenida mientras tanto):
   1. guardar los logs de la API vieja (`docker compose logs --timestamps api`), evidencia de consumo;
   2. `docker compose stop api` en la vieja, para que nadie escriba durante la copia;
   3. `pg_dump -Fc` en la vieja → `pg_restore --clean --if-exists --no-owner` en la nueva (con su
      API detenida); comparar los conteos por estado y arrancar la API nueva;
   4. mover la IP: `aws ec2 associate-address --allocation-id <eipalloc>
      --network-interface-id <InterfazRed de la pila> --allow-reassociation` (segundos).
3. **Que la pila adopte la IP.** El manejador de `AWS::EC2::EIPAssociation` rechaza asociar una IP
   que ya está asociada (`AlreadyExists`), aunque sea a la misma interfaz, así que:
   1. poner el `eipalloc` en `IpElasticaExistente` de `parametros.env`;
   2. crear el *change set* sin ejecutarlo (`aws cloudformation create-change-set …`) y revisar que
      solo reemplace `AsociacionIpPublica` y quite `IpPublica`, sin tocar la instancia;
   3. `aws ec2 disassociate-address` y, enseguida, `aws cloudformation execute-change-set
      --disable-rollback` (sin *rollback*, un fallo no puede devolver la IP temporal a la
      interfaz; si falla, se vuelve a asociar a mano con el paso 2.4);
   4. actualizar el secreto `EC2_HOST` a la IP conservada (`gh secret set EC2_HOST`). Volver a
      correr `desplegar.sh` también lo hace, pero relanza el CD, que recrea el contenedor de la
      API y borra los logs de consumo desde el corte.
4. **Vuelta atrás:** la instancia vieja solo se detiene (`aws ec2 stop-instances`), no se termina;
   basta con devolverle la IP y arrancarla. Se termina cuando la nueva lleve unos días estable.

En otra cuenta no hace falta vaciar `IpElasticaExistente`: ese `eipalloc` solo existe en la
nuestra y `desplegar.sh` lo ignora (sección 2).

## 8. Qué no aplica

- **S3:** Inventario no guarda archivos; su único estado es PostgreSQL (el volumen
  `voltrix-inventario_pgdata` en la EC2 y el PVC `data-postgres-0` en Floci). Por eso ni la
  plantilla ni el Terraform crean buckets.
