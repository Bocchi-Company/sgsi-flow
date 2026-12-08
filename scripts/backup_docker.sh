#!/usr/bin/env bash
set -euo pipefail
umask 077

mode=${1:-}
archive=${2:-}
if [[ $# != 2 || ! "$mode" =~ ^(criar|verificar|restaurar)$ || "$archive" != *.sgsi.zip ]]; then
    echo 'Uso: scripts/backup_docker.sh criar|verificar|restaurar caminho.sgsi.zip' >&2
    exit 2
fi
if [[ ! -f docker-compose.yml ]]; then
    echo 'Execute o comando na pasta do projeto SGSI Flow.' >&2
    exit 2
fi

if [[ "$mode" != verificar ]]; then
    running=$(docker compose ps --status running -q web)
    if [[ -n "$running" ]]; then
        echo 'Pare o serviço web com docker compose stop web antes de continuar.' >&2
        exit 1
    fi
fi

if [[ "$mode" == criar ]]; then
    if [[ -e "$archive" || -L "$archive" ]]; then
        echo 'Já existe um arquivo nesse caminho. Escolha um nome novo para o backup.' >&2
        exit 1
    fi
    partial=$(mktemp -- "${archive}.part.XXXXXX")
    trap 'rm -f -- "$partial"' EXIT
    docker compose run --rm --no-deps -T web python -m app.backup criar > "$partial"
    ln -T -- "$partial" "$archive"
    printf 'Backup criado em %s\n' "$archive"
else
    docker compose run --rm --no-deps -T web python -m app.backup "$mode" < "$archive"
fi
