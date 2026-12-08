#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v docker >/dev/null 2>&1; then
  printf '%s\n' 'Docker não foi encontrado. Instale o Docker Engine e o plugin Docker Compose antes de iniciar.'
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  printf '%s\n' 'Docker Compose não foi encontrado. Instale o plugin docker-compose-plugin.'
  exit 1
fi

if [ ! -f .env ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'Python 3 é necessário para gerar as credenciais iniciais.'
    exit 1
  fi
  printf '%s\n' 'PRIMEIRO ACESSO - SGSI Flow'
  read -r -p 'E-mail do administrador: ' admin_email
  case "$admin_email" in
    *@*.*) ;;
    *) printf '%s\n' 'Informe um e-mail válido.'; exit 1 ;;
  esac
  read -r admin_password session_secret < <(python3 - <<'PY'
import secrets
print(secrets.token_urlsafe(24),secrets.token_urlsafe(48))
PY
)
  old_umask=$(umask)
  umask 077
  {
    printf 'ADMIN_EMAIL=%s\n' "$admin_email"
    printf 'ADMIN_PASSWORD=%s\n' "$admin_password"
    printf 'SESSION_SECRET=%s\n' "$session_secret"
    printf '%s\n' 'COOKIE_SECURE=false' 'APP_PORT=8000'
  } > .env
  umask "$old_umask"
  chmod 600 .env
  printf '\n%s\n' 'Guarde a senha inicial em local seguro. Ela também consta do arquivo privado .env.'
  printf 'Login: %s\nSenha inicial: %s\n\n' "$admin_email" "$admin_password"
else
  printf '%s\n' 'Arquivo .env existente encontrado: as credenciais serão preservadas.'
fi

docker compose up --build -d
printf '\n%s\n' 'Abra http://localhost:8000 no navegador e entre com suas credenciais.'
printf '%s\n' 'Atenção: acesso configurado apenas para a própria máquina (localhost).'
