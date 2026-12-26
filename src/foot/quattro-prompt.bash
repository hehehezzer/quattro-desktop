# Quattro Herdr prompt. Shell builtins only; no commands run at each prompt.
# Sourced by Bash only in an interactive Herdr shell. Other shells keep theirs.
if [[ $- == *i* && ${TERM_PROGRAM-} == herdr ]]; then
    PS1='\[\e[90m\]┌─\[\e[0m\] \u@\h  \w\n\[\e[90m\]└─\[\e[0m\] \$ '
fi
