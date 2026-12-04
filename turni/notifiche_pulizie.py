"""Richiesta #52 (Giulia, 01/12/2026): tutti ricevono una notifica quando una pulizia viene fatta, quando ne viene
creata una nuova (richiesta, straordinaria, Generiche Notturne) e quando il responsabile piazzale la convalida.
Sul telefono con il suono e nella campanella (proposta C: lo stato in maiuscolo nel titolo, nella campanella
un'etichetta colorata: azzurro = fatta, arancione = nuova, verde = convalidata).

Tutto passa da qui, dal salvataggio della pulizia: così vale per ogni pagina da cui la si conferma o convalida.
Le pulizie di gruppo (es. le macchine ottiche, una riga per operatore) mandano una notifica sola."""

import logging
from datetime import timedelta

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from .models import Pulizia

log = logging.getLogger('turni.notifiche_pulizie')

TIPI = {'fatta': 'pul_fatta', 'nuova': 'pul_nuova', 'convalidata': 'pul_convalidata',
        'parziale': 'pul_parziale', 'nonidonea': 'pul_nonidonea'}
ETICHETTE = {'pul_fatta': ('Fatta', 'fatta'), 'pul_nuova': ('Nuova', 'nuova'), 'pul_convalidata': ('Convalidata', 'convalidata'),
             # i tre tasti del responsabile piazzale (Giulia, 03/12/2026): anche il parziale e il non idoneo arrivano a tutti
             'pul_parziale': ('Convalidata in parte', 'parziale'), 'pul_nonidonea': ('Non idonea', 'nonidonea')}


@receiver(pre_save, sender=Pulizia)
def _ricorda_stato(sender, instance, raw=False, **kwargs):
    if raw:
        return
    instance._stato_prima = (Pulizia.objects.filter(pk=instance.pk).values_list('stato', flat=True).first()
                             if instance.pk else None)


@receiver(post_save, sender=Pulizia)
def _dopo_salvataggio(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    p, prima, ora = instance, getattr(instance, '_stato_prima', None), instance.stato
    S = Pulizia.Stato
    if created and p.richiesta_da_id and ora == S.DA_FARE:
        evento = 'nuova'
    elif ora == S.VERIFICATA and prima == S.FATTA and p.verificata_da_id:
        evento = 'convalidata'
    elif ora in (S.PARZIALE, S.NON_IDONEA) and prima == S.FATTA:
        evento = 'parziale' if ora == S.PARZIALE else 'nonidonea'
    elif ora in (S.FATTA, S.VERIFICATA) and prima not in (S.FATTA, *Pulizia.CHIUSE):
        evento = 'fatta'  # anche le voci che vanno subito in archivio (ottiche, controlli) e le pulizie aggiuntive
    else:
        return
    try:
        avvisa_tutti(p, evento)
    except Exception:  # una notifica che non parte non deve mai bloccare il salvataggio della pulizia
        log.exception('Notifica pulizia non inviata (%s, pulizia %s)', evento, p.pk)


def avvisa_tutti(p, evento):
    from django.contrib.auth import get_user_model

    from . import piano_pulizie as pp
    from . import push

    from .models import Notifica

    s = pp.sigla(p.turno.fascia)
    # pulizia di gruppo (stessa voce, stesso giorno e turno): se un'altra riga l'ha appena notificata, basta quella
    if p.elemento_id:
        gruppo = Pulizia.objects.filter(elemento_id=p.elemento_id, turno__data=p.turno.data,
                                        turno__fascia__in=pp.fasce_di(s)).values_list('pk', flat=True)
        if Notifica.objects.filter(tipo=TIPI[evento], oggetto_id__in=list(gruppo),
                                   creata_il__gte=timezone.now() - timedelta(minutes=2)).exists():
            return

    nome = lambda u: getattr(getattr(u, 'dipendente', None), 'nome_breve', None) or (u.get_username() if u else '')
    chi_ha_fatto = p.fatta_da.nome_breve if p.fatta_da_id else p.turno.dipendente.nome_breve
    if evento == 'nuova':
        mittente, persona = p.richiesta_da, f'chiesta da {nome(p.richiesta_da)}'
    elif evento in ('convalidata', 'parziale', 'nonidonea'):
        mittente, persona = p.verificata_da, chi_ha_fatto
    else:
        mittente = p.ok_capoturno_da or p.turno.dipendente.utente
        persona = chi_ha_fatto
    area = dict(pp.AREE).get(pp.area_di(p.turno, p.elemento), '')
    turno = pp.NOMI.get(s, ('', ''))[0]
    etichetta = ETICHETTE[TIPI[evento]][0]
    testo = ' · '.join(x for x in (persona, area, turno) if x)
    tutti = get_user_model().objects.filter(is_active=True).exclude(pk=getattr(mittente, 'pk', None)).values_list('pk', flat=True)
    push.invia(list(tutti), f'{etichetta.upper()} · {p.titolo}', testo, reverse('turni:pulizia_voce', args=[p.pk]),
               mittente=mittente, tipo=TIPI[evento], oggetto_id=p.pk)
