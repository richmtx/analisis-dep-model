"""Predice un partido con el modelo Dixon-Coles (y el modelo principal).

El modelo se ajusta solo con partidos jugados ANTES de la fecha indicada, con
el mismo historial que el servicio: solo MySQL con reports/params.json versión 1,
MySQL + data/MEX.csv con versión 2.
Los equipos se indican por id (tabla teams) o por nombre; el nombre no
distingue mayúsculas ni acentos y basta un fragmento único ("america", "chivas").

Ejemplos:
    python predict.py "Club America" "Guadalajara Chivas" --fecha 2025-03-15
    python predict.py 8 9
    python predict.py --equipos
"""
import argparse
import math
import sys
import unicodedata
from datetime import date

import pandas as pd

from analisis_model.combine import main_probabilities
from analisis_model.config import MIN_TEAM_MATCHES, PARAMS_FILE, load_params
from analisis_model.data import history_before, load_matches, load_teams
from analisis_model.history import load_all_matches
from analisis_model.models import DixonColesModel, EloModel


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return "".join(c for c in s.lower() if c.isalnum() or c == " ").strip()


def resolve_team(query: str, teams: pd.DataFrame) -> pd.Series:
    if query.strip().isdigit():
        hit = teams[teams["id"] == int(query)]
        if hit.empty:
            sys.exit(f"No existe un equipo con id {query}. Usa --equipos para ver la lista.")
        return hit.iloc[0]
    q = _norm(query)
    names = teams["name"].map(_norm)
    exact = teams[names == q]
    if len(exact) == 1:
        return exact.iloc[0]
    partial = teams[names.str.contains(q, regex=False)]
    if len(partial) == 1:
        return partial.iloc[0]
    if partial.empty:
        sys.exit(f"Ningún equipo coincide con «{query}». Usa --equipos para ver la lista.")
    sys.exit(f"«{query}» es ambiguo: {', '.join(partial['name'])}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("local", nargs="?", help="equipo local (id o nombre)")
    ap.add_argument("visitante", nargs="?", help="equipo visitante (id o nombre)")
    ap.add_argument("--fecha", default=date.today().isoformat(), help="fecha del partido AAAA-MM-DD (por defecto hoy)")
    ap.add_argument("--equipos", action="store_true", help="lista los equipos con su id")
    args = ap.parse_args()

    teams = load_teams()
    if args.equipos:
        print(teams[["id", "name"]].rename(columns={"name": "nombre"}).to_string(index=False))
        return
    if not args.local or not args.visitante:
        ap.error("indica equipo local y visitante (o usa --equipos)")

    home = resolve_team(args.local, teams)
    away = resolve_team(args.visitante, teams)
    if home["id"] == away["id"]:
        sys.exit("El local y el visitante son el mismo equipo.")
    try:
        when = pd.Timestamp(args.fecha).normalize()
    except ValueError:
        sys.exit(f"Fecha no válida: {args.fecha} (usa AAAA-MM-DD).")

    all_params = load_params()
    v2 = all_params.get("version") == 2
    history = history_before(load_all_matches() if v2 else load_matches(), when)
    if history.empty:
        sys.exit(f"No hay partidos anteriores al {when.date()} para entrenar el modelo.")
    params = all_params["dixon_coles"]
    model = DixonColesModel(**params).fit(history, as_of=when)
    p = model.predict(int(home["id"]), int(away["id"]))
    main = None
    if v2:
        season = when.year if when.month >= 6 else when.year - 1
        elo = EloModel(**all_params["elo"]).fit(history, season=season)
        main = main_probabilities(elo.predict(int(home["id"]), int(away["id"])), p, all_params["main"])

    def pct(x):
        return f"{x * 100:5.1f} %"

    for side, t in (("local", home), ("visitante", away)):
        n = ((history["home_id"] == t["id"]) | (history["away_id"] == t["id"])).sum()
        if n < MIN_TEAM_MATCHES:
            print(f"Aviso: el {side} solo tiene {n} partidos en el historial; su predicción es poco confiable.")

    gap = (when - history["date"].max()).days
    if gap > 120:
        print(f"Aviso: el último partido del historial es de hace {gap} días; la forma actual de los equipos no está reflejada.")

    origen = "reports/params.json" if PARAMS_FILE.exists() else "valores por defecto de config.py"
    print()
    print(f"  {home['name']} (local)  vs  {away['name']} (visitante)")
    print(f"  Fecha: {when.date()}  ·  Modelo Dixon-Coles")
    print(
        f"  Entrenado con {len(history)} partidos hasta {history['date'].max().date()}  "
        f"(ξ = {params['xi']:g}/día, L2 = {params['ridge']:g}; {origen})"
    )
    print()
    print("  Resultado (marcador a 90 minutos)")
    print(f"    Gana local       {pct(p['p_home'])}")
    print(f"    Empate           {pct(p['p_draw'])}")
    print(f"    Gana visitante   {pct(p['p_away'])}")
    if main is not None:
        print()
        print(f"  Modelo principal ({all_params['main']['model']}, peso Elo {all_params['main']['weight_elo']:g})")
        print(f"    Gana local       {pct(main['home'])}")
        print(f"    Empate           {pct(main['draw'])}")
        print(f"    Gana visitante   {pct(main['away'])}")
    print()
    print("  Goles esperados")
    print(f"    {home['name']:<22} {p['xg_home']:.2f}")
    print(f"    {away['name']:<22} {p['xg_away']:.2f}")
    print()
    print("  Mercados")
    print(f"    Más de 2.5 goles {pct(p['p_over_2_5'])}")
    print(f"    Ambos anotan     {pct(p['p_btts'])}")
    print()
    print("  Marcadores más probables")
    for i, (h, a, prob) in enumerate(p["top_scores"], 1):
        print(f"    {i}. {h}-{a}   {pct(prob)}")
    print()
    print(
        f"  Parámetros ajustados: ventaja de local ×{math.exp(model.home_advantage):.2f} en goles, "
        f"ρ = {model.rho:+.3f}"
    )


if __name__ == "__main__":
    main()
