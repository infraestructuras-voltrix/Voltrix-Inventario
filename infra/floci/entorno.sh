# shellcheck shell=bash
# Variables comunes para trabajar contra Floci. Úsese con: source infra/floci/entorno.sh
# Funciona con bash y con zsh (el shell por defecto de macOS): en zsh, BASH_SOURCE no existe y la
# ruta de este archivo sale de ${(%):-%x}.
# shellcheck disable=SC2296
DIR_FLOCI="$(cd "$(dirname "${BASH_SOURCE[0]:-${(%):-%x}}")" && pwd)"

export AWS_ENDPOINT_URL="${AWS_ENDPOINT_URL:-http://localhost:4566}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"
export AWS_PAGER=""
# Credenciales locales (no versionadas): [default] es el par público test/test que usan
# Terraform y la AWS CLI; [inventario-despliegue] es la clave IAM que crea Terraform y
# con la que kubectl obtiene su token (Floci no acepta test/test para EKS).
export AWS_SHARED_CREDENTIALS_FILE="$DIR_FLOCI/credenciales"
export AWS_CONFIG_FILE=/dev/null
# Solo legible por el usuario: crear.sh guarda aquí la clave IAM de despliegue.
[[ -f "$AWS_SHARED_CREDENTIALS_FILE" ]] ||
  (umask 077 && printf '[default]\naws_access_key_id = test\naws_secret_access_key = test\n' >"$AWS_SHARED_CREDENTIALS_FILE")

export CLUSTER="${CLUSTER:-voltrix-inventario}"
export CONTEXTO="${CONTEXTO:-floci-inventario}"
export PERFIL_DESPLIEGUE="inventario-despliegue"
# Kubeconfig propio para no tocar ~/.kube/config.
export KUBECONFIG="$DIR_FLOCI/kubeconfig"

export TERRAFORM_IMAGEN="${TERRAFORM_IMAGEN:-hashicorp/terraform:1.17.1}"

# Terraform en contenedor: comparte la red del host para llegar a localhost:4566 y usa el
# par público test/test de Floci (no es un secreto: Floci acepta cualquier clave no vacía).
terraform() {
  docker run --rm --network host \
    -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -e AWS_ACCESS_KEY_ID=test -e AWS_SECRET_ACCESS_KEY=test \
    -e TF_VAR_floci_endpoint="$AWS_ENDPOINT_URL" \
    -e TF_VAR_nombre_cluster="$CLUSTER" \
    -v "$DIR_FLOCI/terraform:/trabajo" -w /trabajo \
    "$TERRAFORM_IMAGEN" "$@"
}
