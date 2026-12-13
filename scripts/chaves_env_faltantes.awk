# Recebe o .env atual e o .env.example, nessa ordem. A saída contém só as novas definições.
function open_quote(text, delimiter,    position, char) {
    for (position = 1; position <= length(text); position++) {
        char = substr(text, position, 1)
        if (char == "\\")
            position++
        else if (char == delimiter)
            return ""
    }
    return delimiter
}

FNR == 1 && quote != "" { exit 1 }

{
    if (quote != "") {
        if (include)
            print
        quote = open_quote($0, quote)
        next
    }

    raw = $0
    if (FNR == 1)
        sub(/^\357\273\277/, "", raw)
    line = raw
    sub(/^[[:space:]]*/, "", line)
    commented = sub(/^#[[:space:]]*/, "", line)
    sub(/^export[[:space:]]+/, "", line)

    if (!match(line, /^[A-Za-z_][A-Za-z0-9_]*[[:space:]]*[=:]/)) {
        if (!commented && FILENAME == ARGV[1] && line ~ /^[A-Za-z_][A-Za-z0-9_]*[[:space:]]*$/) {
            sub(/[[:space:]]+$/, "", line)
            known[line] = 1
        }
        next
    }
    separator = RLENGTH
    if (commented && substr(line, separator, 1) != "=")
        next
    name = substr(line, 1, separator - 1)
    sub(/[[:space:]]+$/, "", name)

    include = FILENAME != ARGV[1] && !(name in known)
    known[name] = 1
    if (include)
        print raw

    if (!commented) {
        value = substr(line, separator + 1)
        sub(/^[[:space:]]*/, "", value)
        delimiter = substr(value, 1, 1)
        if (delimiter == "\047" || delimiter == "\"")
            quote = open_quote(substr(value, 2), delimiter)
    }
}

END { if (quote != "") exit 1 }
