# Infraestructura de Inventario: EC2 y Floci

Cómo recrear desde cero los dos entornos de Inventario **solo con el IaC de este repositorio**,
sin pasos en la consola de AWS ni secretos en git (HU-INV-08, criterio 7):

| Entorno | Para qué | IaC | Detalle |
|---|---|---|---|
| **EC2** (AWS real) | La URL que consumen los demás equipos | CloudFormation: [`ec2/inventario.yaml`](ec2/inventario.yaml) + [`ec2/desplegar.sh`](ec2/desplegar.sh) | [README raíz, sección 8](../README.md#8-cicd-y-despliegue) |
| **Floci** (EKS emulado, local) | Orquestación con 2 réplicas | Terraform: [`floci/terraform/`](floci/terraform/) + manifiestos [`../deploy/kubernetes/`](../deploy/kubernetes/) | [`floci/README.md`](floci/README.md) |

Evidencia de cada criterio: [`EVIDENCIA.md`](EVIDENCIA.md).

## 1. Prerrequisitos

| Herramienta | EC2 | Floci |
|---|:-:|:-:|
| AWS CLI v2 | ✓ con credenciales de la cuenta (`aws configure`) | ✓ (contra Floci, sin cuenta real) |
| GitHub CLI `gh`, autenticada como **administrador** del repositorio | ✓ (carga los secretos del CD) | |
| `ssh` y `curl` | ✓ | |
| Docker en **modo root** | | ✓ (Floci arranca k3s con el socket de Docker) |
| `kubectl` | | ✓ |
| Puertos libres `4566` y `6500` | | ✓ |
| Python 3.12 + `pip install -r scripts/demo/requirements.txt` | demo | demo |

No hace falta instalar Terraform: los scripts lo ejecutan en el contenedor `hashicorp/terraform`.
En Windows, todo desde WSL o Git Bash.

Antes de crear la EC2: comprobar en la cuenta la fecha de creación y el plan, y que `t3.micro`
(o `t2.micro`) sea elegible en la región ([`ec2/parametros.env`](ec2/parametros.env), `InstanceType`).

## 2. EC2

```bash
infra/ec2/desplegar.sh                         # región de la AWS CLI
AWS_REGION=us-east-2 infra/ec2/desplegar.sh    # otra región
```

Un solo comando: crea o actualiza la pila `voltrix-inventario` (instancia de 1 GiB con swap de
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
| `IpElasticaExistente` | vacío en una cuenta nueva | Vacío: la pila crea su IP elástica. Con un `eipalloc-…` usa esa IP ya existente (la publicada) en lugar de crear otra; ver sección 6 |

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

## 3. Floci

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
infra/floci/evidencia.sh > infra/floci/EVIDENCIA.md
```

El criterio 6 de la demo **cambia cosas en el clúster**: escribe el estado de `PL-001-PS-07` por
una réplica y lo lee por la otra (y luego al revés, así el activo queda como estaba), y borra un
pod de la API para ver que el Service sigue respondiendo y el pod se recrea. Con
`--sin-borrar-pod` se salta el borrado.

**Destruir:** `infra/floci/quitar-app.sh` (solo la API), `infra/floci/destruir.sh` (clúster, IAM y
VPC) o `infra/floci/destruir.sh --todo` (además Floci y sus volúmenes).

## 4. Si cambia la URL de la EC2

Gracias a la IP elástica, la URL solo cambia si se recrea la pila. Si pasa, **el mismo día**:

1. Apuntar `inventario-voltrix.duckdns.org` a la IP nueva (salida `PublicIp` de la pila; la
   imprime `desplegar.sh` al terminar). Así la URL publicada se mantiene.
2. Actualizar la fila de Inventario en el **Directorio de servicios**: URL base, contrato
   (`/openapi.yaml`), `/health` y fecha de actualización.
3. Avisar en el canal del curso a los equipos que consumen Inventario (2, 4, 5 y 6).

## 5. Dónde vive cada secreto (ninguno está en git)

| Secreto | Dónde | Quién lo crea |
|---|---|---|
| Llave SSH del CD | SSM Parameter Store `/ec2/keypair/<LlaveId>` y secreto `EC2_LLAVE_SSH` de GitHub | CloudFormation y `desplegar.sh` |
| `EC2_HOST`, `EC2_USUARIO` | Secretos de GitHub Actions | `desplegar.sh` |
| Contraseña de PostgreSQL (EC2) | `~/voltrix-inventario/.env` en la instancia (`umask 077`) | UserData de la plantilla, con `openssl rand` |
| Contraseña de PostgreSQL (Floci) | Secret `inventario-db` de Kubernetes | `desplegar-app.sh`; [`secret.example.yaml`](../deploy/kubernetes/secret.example.yaml) solo documenta la forma |
| Clave IAM de despliegue de Floci | `infra/floci/credenciales` (ignorado por git) | `crear.sh`, salida de Terraform |
| Estado de Terraform y kubeconfig | `infra/floci/terraform/terraform.tfstate*`, `infra/floci/kubeconfig` (ignorados) | Terraform y `crear.sh` |

Comprobación (debe salir vacío):

```bash
git ls-files | grep -E '(^|/)\.env$|credenciales$|kubeconfig$|\.tfstate|\.pem$'
```

## 6. Pasar una EC2 hecha a mano a la pila sin cortar el servicio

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

En otra cuenta, `IpElasticaExistente` va vacío: ese `eipalloc` solo existe en la nuestra.
