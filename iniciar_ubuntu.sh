#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

sync_env() (
  env_file=$(realpath -e -- .env)
  stage=$(mktemp -d -- "${env_file%/*}/.sgsi-env.XXXXXX")
  trap 'rm -f -- "$stage/env" "$stage/missing"; rmdir -- "$stage"' EXIT

  cp -p -- "$env_file" "$stage/env"
  if ! LC_ALL=C awk -f scripts/chaves_env_faltantes.awk "$stage/env" .env.example > "$stage/missing"; then
    printf '%s\n' 'Falha na sincronização. Confira se as aspas no .env e no .env.example foram fechadas.' >&2
    exit 1
  fi
  if [ ! -s "$stage/missing" ]; then
    printf '%s\n' 'As chaves do .env já estão sincronizadas.'
    exit 0
  fi
  if ! cmp -s -- "$env_file" "$stage/env"; then
    printf '%s\n' 'O .env foi alterado durante a sincronização. Execute novamente.' >&2
    exit 1
  fi
  {
    printf '\n# Chaves acrescentadas a partir do .env.example\n'
    cat -- "$stage/missing"
  } >> "$stage/env"
  mv -fT -- "$stage/env" "$env_file"
  printf '%s\n' 'Chaves faltantes acrescentadas ao .env.'
)

prepare_env() (
  # Bloqueia outras execuções do deploy durante a preparação do .env.
  flock -x 9
  if [ ! -f .env ]; then
    if [[ "$1" == sync || -e .env || -L .env ]]; then
      printf '%s\n' 'É necessário um arquivo .env válido. Execute ./iniciar_ubuntu.sh para a primeira instalação.' >&2
      exit 1
    fi
    printf '%s\n' 'PRIMEIRO ACESSO - SGSI Flow'
    read -r -p 'E-mail do administrador: ' admin_email
    case "$admin_email" in
      *@*.*) ;;
      *) printf '%s\n' 'Informe um e-mail válido.'; exit 1 ;;
    esac
    admin_password=$(od -An -N24 -tx1 /dev/urandom | tr -d '[:space:]')
    session_secret=$(od -An -N48 -tx1 /dev/urandom | tr -d '[:space:]')
    (
      umask 077
      set -o noclobber
      {
        printf 'ADMIN_EMAIL=%s\n' "$admin_email"
        printf 'ADMIN_PASSWORD=%s\n' "$admin_password"
        printf 'SESSION_SECRET=%s\n' "$session_secret"
      } > .env
    )
    printf '\n%s\n' 'Guarde a senha inicial em local seguro. Ela também consta do arquivo privado .env.'
    printf 'Login: %s\nSenha inicial: %s\n\n' "$admin_email" "$admin_password"
  fi
  sync_env
) 9< .

if [[ "$#" -eq 1 && "$1" == --sync-env ]]; then
  prepare_env sync
  exit 0
fi
if [ "$#" -ne 0 ]; then
  printf '%s\n' 'Uso: ./iniciar_ubuntu.sh [--sync-env]' >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  printf '%s\n' 'Docker não foi encontrado. Instale o Docker Engine e o plugin Docker Compose antes de iniciar.'
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  printf '%s\n' 'Docker Compose não foi encontrado. Instale o plugin docker-compose-plugin.'
  exit 1
fi

prepare_env deploy

docker compose up --build -d --wait --wait-timeout 90
published_address=$(docker compose port web 8000)
printf '\nSGSI Flow iniciou. Porta publicada em %s.\n' "$published_address"
if [[ "$published_address" == 127.0.0.1:* ]]; then
  printf 'Abra http://%s no navegador.\n' "$published_address"
fi
