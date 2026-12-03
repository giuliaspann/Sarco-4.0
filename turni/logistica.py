"""Logistica: le basi per pianificare (step 1, richiesta #73; riunione con il responsabile logistica del 03/12/2026).

- La settimana di ogni luogo: aperto, chiuso, fermo (lavori, manutenzioni) o con limiti, dagli avvisi con le date.
- Il mezzo giusto per un prodotto in un sito: l'eccezione del sito vince, poi il preferito del prodotto, poi quello del luogo.
- Le omologhe delle discariche: quanto è già stato conferito e quanto manca alla scadenza.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from .models import MEZZI_DI_CARICO, LuogoTrasporti, NotaLuogo, Servizio

NOMI_GIORNI = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']
NOME_MEZZO = dict(MEZZI_DI_CARICO)
AVVISO_OMOLOGA_GIORNI = 30


def lunedi_di(giorno):
    return giorno - timedelta(days=giorno.weekday())


def avvisi(luogo, da, a):
    """Le note con date che toccano il periodo da-a (comprese)."""
    return [n for n in luogo.note_pianificazione.all()
            if n.dal is not None and n.dal <= a and (n.al or n.dal) >= da]


def giorno_del_luogo(luogo, giorno, note=None):
    """{'data', 'stato': aperto/chiuso/fermo/limitato, 'testo', 'nota'} per quel giorno."""
    note = avvisi(luogo, giorno, giorno) if note is None else [n for n in note if n.dal <= giorno <= (n.al or n.dal)]
    for effetto, stato in ((NotaLuogo.Effetto.FERMO, 'fermo'), (NotaLuogo.Effetto.LIMITATO, 'limitato')):
        n = next((n for n in note if n.effetto == effetto), None)
        if n:
            return {'data': giorno, 'stato': stato, 'testo': 'fermo' if stato == 'fermo' else 'limiti', 'nota': n.testo}
    if luogo.giorni_apertura and str(giorno.weekday()) not in luogo.giorni_apertura:
        return {'data': giorno, 'stato': 'chiuso', 'testo': 'chiuso', 'nota': ''}
    nota = next((n.testo for n in note), '')
    return {'data': giorno, 'stato': 'aperto', 'testo': 'aperto', 'nota': nota}


def settimana(luogo, lunedi):
    note = avvisi(luogo, lunedi, lunedi + timedelta(days=6))
    giorni = []
    for i in range(7):
        g = giorno_del_luogo(luogo, lunedi + timedelta(days=i), note)
        g['nome'] = f'{NOMI_GIORNI[i]} {g["data"].day}'
        giorni.append(g)
    return giorni


def mezzi_del_luogo(luogo):
    """[(codice, nome, ammesso, preferito)] per i chip della scheda."""
    ammessi = luogo.ammessi()
    return [(k, n, not ammessi or k in ammessi, k == luogo.mezzo_preferito) for k, n in MEZZI_DI_CARICO]


def mezzo_per(prodotto, luogo=None):
    """Il mezzo da usare per quel prodotto in quel sito, e perché. None se non c'è una regola."""
    if prodotto is None:
        return None
    if luogo is not None:
        ecc = prodotto.eccezioni.filter(luogo=luogo).first()
        if ecc:
            return ecc.mezzo, f'eccezione di {luogo}' + (f': {ecc.nota}' if ecc.nota else '')
    candidati = prodotto.ammessi() or [k for k, _ in MEZZI_DI_CARICO]
    if luogo is not None and luogo.ammessi():
        candidati = [m for m in candidati if m in luogo.ammessi()]
    if prodotto.mezzo_preferito and prodotto.mezzo_preferito in candidati:
        return prodotto.mezzo_preferito, 'preferito per il prodotto'
    if luogo is not None and luogo.mezzo_preferito and luogo.mezzo_preferito in candidati:
        return luogo.mezzo_preferito, f'preferito per {luogo}'
    if len(candidati) == 1:
        return candidati[0], 'unico mezzo possibile'
    return None


def stato_omologa(o, oggi=None):
    """{'conferite', 'restano', 'percento', 'giorni', 'avviso'}: le tonnellate contano i servizi conclusi verso la discarica."""
    oggi = oggi or timezone.localdate()
    qs = Servizio.objects.filter(scarico=o.luogo, stato=Servizio.Stato.CONCLUSO, data__lte=o.scadenza)
    if o.rilasciata_il:
        qs = qs.filter(data__gte=o.rilasciata_il)
    conferite = qs.aggregate(t=Sum('quantita_t'))['t'] or Decimal('0')
    restano = (o.quantita_t - conferite) if o.quantita_t is not None else None
    percento = int(min(100, conferite * 100 / o.quantita_t)) if o.quantita_t else 0
    giorni = (o.scadenza - oggi).days
    avviso = None
    if giorni < 0:
        avviso = (f'Omologa scaduta il {o.scadenza:%d/%m/%Y}: non si può conferire', 'rosso')
    elif giorni <= AVVISO_OMOLOGA_GIORNI:
        avviso = (f'Omologa in scadenza tra {giorni} giorni: rinnovarla entro il {o.scadenza:%d/%m/%Y}', 'arancio')
    elif restano is not None and o.quantita_t and restano <= o.quantita_t / 10:
        avviso = (f'Restano solo {restano:g} t autorizzate', 'arancio')
    return {'conferite': conferite, 'restano': restano, 'percento': percento, 'barra': int(round(percento / 5) * 5), 'giorni': giorni, 'avviso': avviso}


def luoghi_con_avvisi(lunedi):
    """Gli id dei luoghi con un avviso (fermo o limiti) nella settimana."""
    fine = lunedi + timedelta(days=6)
    return set(NotaLuogo.objects.filter(dal__isnull=False, dal__lte=fine).filter(Q(al__gte=lunedi) | Q(al__isnull=True, dal__gte=lunedi))
               .exclude(effetto=NotaLuogo.Effetto.NOTA).values_list('luogo_id', flat=True))


__all__ = ['LuogoTrasporti', 'settimana', 'mezzo_per', 'stato_omologa', 'luoghi_con_avvisi', 'lunedi_di', 'mezzi_del_luogo']
