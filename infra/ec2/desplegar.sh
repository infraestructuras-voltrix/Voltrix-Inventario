#!/usr/bin/env bash
# Crea o actualiza la EC2 de Inventario con CloudFormation y despliega la API, sin pasos manuales:
#   1. lee los parámetros de parametros.env (VPC y subred por defecto si se dejan vacías);
#   2. crea o actualiza la pila (instancia, grupo de seguridad, llave SSH e IP elástica);
#   3. espera a que termine el arranque de la instancia (swap, Docker y .env);
#   4. carga los secretos EC2_HOST, EC2_USUARIO y EC2_LLAVE_SSH en el repositorio de GitHub;
#   5. lanza el workflow CD, que despliega la API.
# Se puede ejecutar de nuevo: actualiza la pila solo si la plantilla o los parámetros cambiaron.
#
# Con --sin-cd (recrear en otra cuenta de AWS, sin tocar el CD del equipo) los pasos 4 y 5
# cambian: no usa GitHub; copia docker-compose.yaml por SSH, levanta la imagen pública de GHCR
# (API_IMAGEN:API_TAG; por defecto la fijada en deploy/kubernetes/30-api.yaml) y comprueba
# /health desde fuera. Sin --sin-cd, correrlo desde otra cuenta reescribe los secretos del CD de
# producción y la próxima vez el CD desplegaría en esa EC2.
#
# Requisitos: AWS CLI v2 con credenciales (aws configure o variables AWS_*), ssh y curl. Sin
# --sin-cd, además GitHub CLI autenticada (gh auth login) como administrador del repositorio.
#
# Uso:  infra/ec2/desplegar.sh
#       infra/ec2/desplegar.sh --sin-cd
#       API_TAG=<commit de main> infra/ec2/desplegar.sh --sin-cd
#       AWS_REGION=us-east-1 PILA=voltrix-inventario REPOSITORIO=org/repo infra/ec2/desplegar.sh
# Para eliminar todo: aws cloudformation delete-stack --stack-name voltrix-inventario
set -euo pipefail

directorio=$(cd "$(dirname "$0")" && pwd)
plantilla="$directorio/inventario.yaml"
archivo_parametros="$directorio/parametros.env"
pila="${PILA:-voltrix-inventario}"
usuario_ssh=ubuntu

error() { echo "Error: $*" >&2; exit 1; }
paso() { printf '\n==> %s\n' "$*"; }

sin_cd=false
for argumento in "$@"; do
  case "$argumento" in
    --sin-cd) sin_cd=true ;;
    -h | --help) sed -n '2,/^set -euo/{/^set -euo/d;s/^# \{0,1\}//;p;}' "$0"; exit 0 ;;
    *) error "argumento desconocido: $argumento (ver --help)" ;;
  esac
done

if $sin_cd; then
  requeridos="aws ssh curl"
else
  requeridos="aws gh ssh"
fi
for comando in $requeridos; do
  command -v "$comando" >/dev/null || error "falta '$comando' en el PATH"
done
aws sts get-caller-identity >/dev/null || error "la AWS CLI no tiene credenciales válidas (aws configure)"

if $sin_cd; then
  # La misma imagen que usa Floci, salvo que se pida otra: así los dos entornos corren el mismo
  # commit y la versión no depende de lo que haya en :latest.
  manifiesto_api="$directorio/../../deploy/kubernetes/30-api.yaml"
  referencia=$(sed -nE 's#^[[:space:]]*image:[[:space:]]*([^[:space:]]*/voltrix-inventario-api):([^[:space:]]+).*#\1 \2#p' \
    "$manifiesto_api" 2>/dev/null | head -n 1)
  API_IMAGEN="${API_IMAGEN:-${referencia% *}}"
  API_TAG="${API_TAG:-${referencia#* }}"
  [[ -n "$API_IMAGEN" && -n "$API_TAG" ]] ||
    error "no se encontró la imagen de la API en $manifiesto_api; defina API_IMAGEN y API_TAG"

  # Descarga anónima del manifiesto, como lo hará la EC2: falla aquí, antes de crear nada, si
  # el tag no existe o la imagen no es pública.
  ruta="${API_IMAGEN#ghcr.io/}"
  token=$(curl -fsS "https://ghcr.io/token?scope=repository:$ruta:pull" |
    sed -nE 's/.*"token":"([^"]*)".*/\1/p') || token=""
  curl -fsS -o /dev/null -H "Authorization: Bearer $token" \
    -H "Accept: application/vnd.oci.image.index.v1+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.docker.distribution.manifest.v2+json" \
    "https://ghcr.io/v2/$ruta/manifests/$API_TAG" ||
    error "la imagen $API_IMAGEN:$API_TAG no existe o no es pública en GHCR"
else
  gh auth status >/dev/null 2>&1 || error "la GitHub CLI no está autenticada (gh auth login)"
  repositorio="${REPOSITORIO:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
fi

# --- 1. Parámetros --------------------------------------------------------------------------
# Sin arreglos asociativos: funciona también con el bash 3.2 de macOS.
tipo=t3.micro
puerto=7060
vpc=""
subred=""
sobrescrituras=()
while IFS='=' read -r clave valor || [[ -n "$clave" ]]; do
  clave="${clave//[[:space:]]/}"
  if [[ -z "$clave" || "$clave" == \#* ]]; then
    continue
  fi
  valor="${valor#"${valor%%[![:space:]]*}"}"
  valor="${valor%"${valor##*[![:space:]]}"}"
  case "$clave" in
    VpcId) vpc="$valor" ;;
    PublicSubnet) subred="$valor" ;;
    *)
      if [[ "$clave" == InstanceType && -n "$valor" ]]; then
        tipo="$valor"
      fi
      if [[ "$clave" == ApiPuerto && -n "$valor" ]]; then
        puerto="$valor"
      fi
      # La IP elástica publicada solo existe en la cuenta del equipo. En otra cuenta (o región)
      # se ignora y la pila crea su propia IP. Cualquier otro error detiene el script: si se
      # quitara por un fallo de permisos, la pila del equipo soltaría la IP publicada.
      if [[ "$clave" == IpElasticaExistente && -n "$valor" ]]; then
        if ! respuesta=$(aws ec2 describe-addresses --allocation-ids "$valor" 2>&1 </dev/null); then
          if [[ "$respuesta" == *InvalidAllocationID.NotFound* ]]; then
            echo "Aviso: la IP elástica $valor no existe en esta cuenta y región; la pila crea una propia" >&2
            valor=""
          else
            error "no se pudo consultar la IP elástica $valor: $respuesta"
          fi
        fi
      fi
      if [[ -n "$valor" ]]; then
        sobrescrituras+=("$clave=$valor")
      fi
      ;;
  esac
done < "$archivo_parametros"

if [[ -z "$vpc" ]]; then
  vpc=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
  [[ "$vpc" != None ]] ||
    error "la región no tiene VPC por defecto: defina VpcId y PublicSubnet en $archivo_parametros"
fi
if [[ -z "$subred" ]]; then
  # Zonas de la región donde existe el tipo de instancia (t3.micro no está en todas).
  zonas=$(aws ec2 describe-instance-type-offerings --location-type availability-zone \
    --filters "Name=instance-type,Values=$tipo" --query 'InstanceTypeOfferings[].Location' --output text)
  [[ -n "$zonas" ]] || error "$tipo no está disponible en esta región"
  subred=$(aws ec2 describe-subnets --filters \
    "Name=vpc-id,Values=$vpc" "Name=default-for-az,Values=true" \
    "Name=availability-zone,Values=$(tr -s '[:space:]' ',' <<<"$zonas" | sed 's/,$//')" \
    --query 'sort_by(Subnets, &AvailabilityZone)[0].SubnetId' --output text)
  [[ "$subred" != None ]] ||
    error "no hay una subred por defecto donde exista $tipo: defina PublicSubnet en $archivo_parametros"
fi
sobrescrituras+=("VpcId=$vpc" "PublicSubnet=$subred")

# --- 2. Pila de CloudFormation ----------------------------------------------------------------
paso "Creando o actualizando la pila $pila en $(aws configure get region || echo "${AWS_REGION:-}")"
printf '    %s\n' "${sobrescrituras[@]}"
aws cloudformation deploy --stack-name "$pila" --template-file "$plantilla" \
  --parameter-overrides "${sobrescrituras[@]}" --no-fail-on-empty-changeset \
  --tags Proyecto=voltrix Equipo=1 Servicio=inventario

salida() {
  aws cloudformation describe-stacks --stack-name "$pila" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
llave_id=$(salida LlaveId)
# La IP se lee de la instancia: con IpElasticaExistente la pila solo conoce su AllocationId.
ip=$(aws ec2 describe-instances --instance-ids "$(salida InstanceId)" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)

# --- 3. Arranque de la instancia --------------------------------------------------------------
temporal=$(mktemp -d)
trap 'rm -rf "$temporal"' EXIT
llave="$temporal/llave"
(umask 077 && aws ssm get-parameter --name "/ec2/keypair/$llave_id" --with-decryption \
  --query Parameter.Value --output text > "$llave")

ssh_ec2() {
  ssh -i "$llave" -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="$temporal/known_hosts" "$usuario_ssh@$ip" "$@"
}

paso "Esperando a que la instancia $ip acepte SSH"
for intento in $(seq 1 30); do
  ssh_ec2 true 2>/dev/null && break
  [[ $intento -lt 30 ]] || error "no se pudo entrar por SSH a $ip"
  sleep 10
done

paso "Esperando a que termine el arranque (swap, Docker y .env)"
estado=0
ssh_ec2 'cloud-init status --wait >/dev/null' || estado=$?
# 0: terminó bien; 2: terminó con advertencias no críticas.
[[ $estado -eq 0 || $estado -eq 2 ]] ||
  error "el arranque de la instancia falló; revisar /var/log/voltrix-inventario.log en la EC2"
ssh_ec2 'docker compose version >/dev/null && test -f ~/voltrix-inventario/.env' ||
  error "la instancia no quedó lista (Docker o .env); revisar /var/log/voltrix-inventario.log"

if $sin_cd; then
  # --- 4 y 5 sin CD: la API se despliega por SSH, como lo haría cd.yml ------------------------
  paso "Desplegando $API_IMAGEN:$API_TAG por SSH (sin tocar el CD del repositorio)"
  # Si ya corre otra versión, esta EC2 probablemente es la de producción: no se reemplaza.
  ssh_ec2 bash -s -- "$API_IMAGEN:$API_TAG" "${REEMPLAZAR:-0}" <<'EOF' ||
set -euo pipefail
cd ~/voltrix-inventario
contenedor=$(docker compose ps -q api 2>/dev/null || true)
[ -n "$contenedor" ] || exit 0
actual=$(docker inspect --format '{{.Config.Image}}' "$contenedor")
if [ "$actual" != "$1" ] && [ "$2" != 1 ]; then
  echo "Ya corre una API con $actual. --sin-cd es para una pila nueva; para reemplazarla de" >&2
  echo "todos modos: REEMPLAZAR=1 (o PILA=<otro nombre> para crear otra pila)." >&2
  exit 1
fi
EOF
    error "no se desplegó nada"
  ssh_ec2 'cat > ~/voltrix-inventario/docker-compose.yaml' < "$directorio/../../docker-compose.yaml"
  ssh_ec2 bash -s -- "$API_IMAGEN" "$API_TAG" <<'EOF' ||
set -euo pipefail
cd ~/voltrix-inventario
export API_IMAGEN="$1" API_TAG="$2"
docker compose pull
docker compose up -d --remove-orphans --wait --wait-timeout 180
curl -fsS --retry 10 --retry-all-errors --retry-delay 3 "http://$(docker compose port api 8080)/health"
echo
EOF
    error "la API no quedó saludable; revisar en la EC2: cd voltrix-inventario && docker compose logs api"

  paso "Comprobando /health desde fuera de AWS"
  curl -fsS --retry 10 --retry-all-errors --retry-delay 3 -H 'X-Equipo-Consumidor: equipo-1' \
    "http://$ip:$puerto/health" || error "la API no responde en http://$ip:$puerto (grupo de seguridad)"
  echo

  paso "Listo"
  echo "API:      http://$ip:$puerto/health"
  echo "Contrato: http://$ip:$puerto/openapi.yaml"
  echo "Imagen:   $API_IMAGEN:$API_TAG"
  echo "SSH:      aws ssm get-parameter --name /ec2/keypair/$llave_id --with-decryption --query Parameter.Value --output text"
  echo
  echo "Esta EC2 no está conectada al CD: los merges a main no la actualizan. Otra versión:"
  echo "  API_TAG=<commit de main> REEMPLAZAR=1 infra/ec2/desplegar.sh --sin-cd"
  echo "Destruir (borra también el catálogo de esta EC2):"
  echo "  aws cloudformation delete-stack --stack-name $pila && aws cloudformation wait stack-delete-complete --stack-name $pila"
  exit 0
fi

# --- 4. Secretos del pipeline -----------------------------------------------------------------
paso "Cargando los secretos del CD en $repositorio"
# Los valores van por la entrada estándar: no quedan en la línea de comandos.
printf '%s' "$ip" | gh secret set EC2_HOST --repo "$repositorio"
printf '%s' "$usuario_ssh" | gh secret set EC2_USUARIO --repo "$repositorio"
gh secret set EC2_LLAVE_SSH --repo "$repositorio" < "$llave"

# --- 5. Despliegue ----------------------------------------------------------------------------
if gh api "repos/$repositorio/contents/.github/workflows/cd.yml?ref=main" --silent 2>/dev/null; then
  paso "Lanzando el workflow CD sobre main"
  gh workflow run cd.yml --repo "$repositorio" --ref main
  echo "Seguir el despliegue: gh run watch --repo $repositorio"
else
  paso "cd.yml todavía no está en main: el primer despliegue ocurre al fusionar develop en main"
fi

paso "Listo"
echo "API:      http://$ip:$puerto/health"
echo "Contrato: http://$ip:$puerto/openapi.yaml"
echo "SSH:      la llave está en Parameter Store, /ec2/keypair/$llave_id"
echo
echo "Si la IP o el puerto cambiaron (pila nueva), el mismo día:"
echo "  - actualizar DuckDNS (inventario-voltrix.duckdns.org) para que apunte a $ip, y"
echo "  - actualizar la fila de Inventario en el Directorio de servicios (URL base, contrato,"
echo "    /health y fecha). Ver infra/README.md, sección 5."
