"""Macchine ottiche (metà e fine turno): durata della pulizia e avviso da 15 a 30 minuti (Giulia, 04/12/2026).
Fine turno: si conferma negli ultimi 30 minuti, avviso 30 minuti prima della fine. Metà turno: avviso 30 minuti dopo metà turno."""

from django.db import migrations


def metti(apps, minuti):
    E = apps.get_model('turni', 'ElementoPulizia')
    testo = f'{minuti} minuti. 2 OdL competenti per le macchine ottiche (prima chi ha 1, poi chi ha 2); ' \
            'il Capo Turno tocca «Pulizia ottiche iniziata» e poi «Pulizia ottiche conclusa».'
    E.objects.filter(nome='Macchine ottiche - metà turno').update(durata=minuti, avviso_minuti=minuti,
                                                                 istruzioni=f'Metà turno · {testo}')
    E.objects.filter(nome='Macchine ottiche - fine turno').update(durata=minuti, avviso_minuti=minuti, minuti_prima_fine=minuti,
                                                                 istruzioni=f'Fine turno · {testo}')


class Migration(migrations.Migration):
    dependencies = [('turni', '0109_vagli_senza_rp')]
    operations = [migrations.RunPython(lambda apps, se: metti(apps, 30), lambda apps, se: metti(apps, 15))]
