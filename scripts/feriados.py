"""
Calendário de feriados que valem para a 1ª Policlínica (Campinho, cidade do
Rio de Janeiro): nacionais, estaduais (RJ) e municipais (Rio de Janeiro),
mais os pontos facultativos mais comuns -- usados só como referência pela
auditoria (o que vale é o que a administração marcar na escala).
"""
from datetime import date, timedelta

FIXOS = {
    (1, 1): ("Confraternização Universal", "nacional"),
    (1, 20): ("São Sebastião", "municipal"),
    (4, 21): ("Tiradentes", "nacional"),
    (4, 23): ("São Jorge", "estadual"),
    (5, 1): ("Dia do Trabalho", "nacional"),
    (9, 7): ("Independência do Brasil", "nacional"),
    (10, 12): ("Nossa Senhora Aparecida", "nacional"),
    (11, 2): ("Finados", "nacional"),
    (11, 15): ("Proclamação da República", "nacional"),
    (11, 20): ("Dia Nacional de Zumbi e da Consciência Negra", "nacional"),
    (12, 25): ("Natal", "nacional"),
}

FACULTATIVOS_FIXOS = {
    (10, 28): "Dia do Servidor Público",
    (12, 24): "Véspera de Natal",
    (12, 31): "Véspera de Ano-Novo",
}


def pascoa(ano):
    """Domingo de Páscoa (algoritmo de Meeus/Jones/Butcher)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def feriados(ano):
    """{date: (nome, esfera)} -- esfera: nacional, estadual, municipal."""
    out = {date(ano, m, d): v for (m, d), v in FIXOS.items()}
    p = pascoa(ano)
    out[p - timedelta(days=2)] = ("Sexta-feira Santa", "nacional")
    out[p - timedelta(days=47)] = ("Carnaval (terça-feira)", "estadual")
    return out


def pontos_facultativos(ano):
    """{date: nome} -- dias em que o expediente costuma ser dispensado."""
    out = {date(ano, m, d): n for (m, d), n in FACULTATIVOS_FIXOS.items()}
    p = pascoa(ano)
    out[p - timedelta(days=48)] = "Carnaval (segunda-feira)"
    out[p - timedelta(days=46)] = "Quarta-feira de Cinzas (até 14h)"
    out[p + timedelta(days=60)] = "Corpus Christi"
    return out
