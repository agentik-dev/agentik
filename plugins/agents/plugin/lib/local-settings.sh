# Shared by the Bash launchers. The settings report reads the same four columns.
# agentik-r1 6.3 keeps the old folder only while the new one is absent.
migrated() {
    if [[ -e "$1" || ! -e "$2" ]]; then printf '%s' "$1"; else printf '%s' "$2"; fi
}

local_settings() {
    local prefix=$1 key target base value
    while IFS=$'\t' read -r key target base value; do
        [[ $key == "$prefix"* ]] || continue
        [[ $key =~ ^[A-Z_][A-Z0-9_]*$ && $target =~ ^[A-Z_][A-Z0-9_]*$ ]] || return 2
        case $base in
            literal) ;;
            empty) value= ;;
            home) value=$HOME/$value ;;
            secrets) value=${AGENTIK_AGENTS_SECRETS:-${XDG_CONFIG_HOME:-$HOME/.config}/agentik/agents/secrets}/$value ;;
            *) return 2 ;;
        esac
        printf -v "$target" '%s' "${!key:-$value}"
    done < "$2/local-settings.tsv"
}
