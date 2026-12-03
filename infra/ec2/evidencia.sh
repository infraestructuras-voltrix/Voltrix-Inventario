#!/usr/bin/env bash
# Imprime en Markdown la evidencia de la EC2 de Inventario para la entrega (HU-INV-08):
#   infra/ec2/evidencia.sh > infra/ec2/EVIDENCIA.md
#
# Todo es de solo lectura: no reinicia, no despliega y no borra nada.
#   1. AWS CLI: pila, tipo de instancia, región, IP y reglas de entrada del grupo de seguridad.
#   2. Desde esta máquina (fuera de AWS): /health, el activo semilla y los puertos 22, API y 5432.
#   3. Por SSH: swap, memoria, límites y uso de los contenedores, volumen y puertos en escucha.
# Las peticiones HTTP van con X-Equipo-Consumidor: equipo-1, para no confundirse en los logs con
# el consumo de los demás equipos (T-INV-11).
#
# Requisitos: AWS CLI v2 con credenciales de la cuenta de la pila, curl y ssh. La llave SSH se
# lee de Parameter Store (como desplegar.sh) o se pasa con LLAVE=ruta.
#
# Uso:  infra/ec2/evidencia.sh > infra/ec2/EVIDENCIA.md
#       PILA=voltrix-inventario DOMINIO=inventario-voltrix.duckdns.org LLAVE=~/.ssh/cd infra/ec2/evidencia.sh
#       URL=http://3.133.178.48:7060 infra/ec2/evidencia.sh     (otra URL completa)
set -euo pipefail

pila="${PILA:-voltrix-inventario}"
# Dominio publicado en el Directorio (DuckDNS). La pila no lo conoce: solo sabe la IP elástica.
dominio="${DOMINIO:-inventario-voltrix.duckdns.org}"
usuario_ssh="${USUARIO_SSH:-ubuntu}"
equipo="equipo-1"

error() { echo "Error: $*" >&2; exit 1; }
for comando in aws curl ssh; do
  command -v "$comando" >/dev/null || error "falta '$comando' en el PATH"
done
aws sts get-caller-identity >/dev/null || error "la AWS CLI no tiene credenciales válidas (aws configure)"

salida_pila() {
  aws cloudformation describe-stacks --stack-name "$pila" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
instancia=$(salida_pila InstanceId)
llave_id=$(salida_pila LlaveId)
ip=$(aws ec2 describe-instances --instance-ids "$instancia" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
# URL publicada (Directorio): el dominio con el ApiPuerto de la pila.
url="${URL:-http://$dominio:$(salida_pila ApiPuerto)}"
url="${url%/}"
host_url=$(sed -E 's#^[a-z]+://([^:/]+).*#\1#' <<<"$url")
puerto_api=$(sed -nE 's#^[a-z]+://[^:/]+:([0-9]+).*#\1#p' <<<"$url")
puerto_api="${puerto_api:-80}"

temporal=$(mktemp -d)
trap 'rm -rf "$temporal"' EXIT
if [[ -n "${LLAVE:-}" ]]; then
  llave="$LLAVE"
else
  llave="$temporal/llave"
  (umask 077 && aws ssm get-parameter --name "/ec2/keypair/$llave_id" --with-decryption \
    --query Parameter.Value --output text > "$llave")
fi

ssh_ec2() {
  ssh -i "$llave" -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR \
    -o UserKnownHostsFile="$temporal/known_hosts" "$usuario_ssh@$ip" "$@"
}

seccion() {
  echo
  echo "## $1"
  echo
  echo '```'
  shift
  "$@" 2>&1 || echo "(el comando terminó con error $?)"
  echo '```'
}

# Muestra el comando y lo ejecuta en la EC2.
remoto() {
  echo "\$ $*"
  ssh_ec2 "$@"
  echo
}

# Intenta abrir una conexión TCP (sin nc: /dev/tcp de bash).
puerto() {
  if timeout 4 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; then
    echo "$1:$2  abierto"
  else
    echo "$1:$2  cerrado o filtrado"
  fi
}

desde_fuera() {
  echo "Cliente: $(uname -sr) fuera de AWS → $url"
  echo
  for ruta in /health "/activos/PL-001-PS-07"; do
    echo "\$ curl -H 'X-Equipo-Consumidor: $equipo' $url$ruta"
    curl -sS -m 10 -H "X-Equipo-Consumidor: $equipo" -w '\nHTTP %{http_code} · %{time_total} s\n' "$url$ruta" || true
    echo
  done
  echo "\$ curl -o /dev/null $url/openapi.yaml"
  curl -sS -m 10 -o /dev/null -H "X-Equipo-Consumidor: $equipo" -w 'HTTP %{http_code} · %{size_download} bytes\n' "$url/openapi.yaml" || true
  echo
  echo "Puertos (conexión TCP desde esta máquina):"
  for p in "$puerto_api" 22 5432; do
    puerto "$host_url" "$p"
  done
}

# El dominio de la URL publicada debe resolver a la IP elástica de la instancia de la pila.
dominio_apunta() {
  local resuelta
  resuelta=$(getent ahostsv4 "$host_url" | awk 'NR == 1 {print $1}')
  echo "IP elástica de la instancia: $ip"
  echo "$host_url resuelve a: ${resuelta:-(no resuelve)}"
  if [[ "$resuelta" == "$ip" ]]; then
    echo "✓ coinciden"
  else
    echo "✗ NO coinciden: actualizar DuckDNS (infra/README.md, sección 4)"
  fi
}

reglas_de_entrada() {
  local grupos
  grupos=$(aws ec2 describe-instances --instance-ids "$instancia" \
    --query 'Reservations[0].Instances[0].SecurityGroups[].GroupId' --output text)
  # SC2086: varios ids separados por espacios. SC2016: las comillas invertidas son de JMESPath.
  # shellcheck disable=SC2086,SC2016
  aws ec2 describe-security-groups --group-ids $grupos \
    --query 'SecurityGroups[].IpPermissions[].{protocolo:IpProtocol,desde:FromPort,hasta:ToPort,origen:join(`,`,IpRanges[].CidrIp)}' \
    --output table
}

echo "# Evidencia EC2 · Inventario · $(date --iso-8601=seconds)"
echo
echo "Pila \`$pila\`, región \`$(aws configure get region || echo "${AWS_REGION:-?}")\`, URL publicada \`$url\`."

# shellcheck disable=SC2016 # las comillas invertidas son de JMESPath, no de bash
seccion "Pila de CloudFormation" aws cloudformation describe-stacks --stack-name "$pila" \
  --query 'Stacks[0].{estado:StackStatus,creada:CreationTime,actualizada:LastUpdatedTime,parametros:Parameters[?ParameterKey!=`VpcId` && ParameterKey!=`PublicSubnet`]}' \
  --output yaml
seccion "Instancia" aws ec2 describe-instances --instance-ids "$instancia" \
  --query 'Reservations[0].Instances[0].{tipo:InstanceType,estado:State.Name,lanzada:LaunchTime,zona:Placement.AvailabilityZone,ipPublica:PublicIpAddress,imagen:ImageId,imdsv2:MetadataOptions.HttpTokens}' \
  --output table
seccion "Grupo de seguridad: reglas de entrada" reglas_de_entrada
seccion "El dominio publicado apunta a la IP elástica" dominio_apunta
seccion "Desde fuera de AWS" desde_fuera
seccion "En la EC2: swap y memoria" remoto 'swapon --show; echo; free -m'
seccion "En la EC2: contenedores (límites de memoria y reinicio)" remoto \
  "cd ~/voltrix-inventario && docker compose ps && echo && docker inspect --format '{{.Name}}  mem_limit={{.HostConfig.Memory}}  restart={{.HostConfig.RestartPolicy.Name}}  inicio={{.State.StartedAt}}' \$(docker compose ps -q)"
seccion "En la EC2: docker stats --no-stream" remoto 'docker stats --no-stream'
seccion "En la EC2: imágenes y volumen de PostgreSQL" remoto \
  "cd ~/voltrix-inventario && docker compose images && echo && docker volume inspect voltrix-inventario_pgdata --format '{{.Name}}  creado {{.CreatedAt}}'"
seccion "En la EC2: puertos en escucha (5432 no debe aparecer)" remoto 'ss -tlnH'
seccion "En la EC2: puerto de la API en el .env (sin la contraseña)" remoto 'grep ^API_PUERTO_HOST= ~/voltrix-inventario/.env'
