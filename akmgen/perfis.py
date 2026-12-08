"""Aparelhos de verdade para o 📱 Aparelho novo (fingerprint).

Vieram do waydroid-perfis.json do Akmgen. Ficam aqui dentro (e não num .json ao lado) para o
PainelTextos.exe levar a lista junto, sem arquivo extra na pasta do cliente.
"""

# nome -> dados do aparelho; "marca" serve para filtrar (samsung, google, xiaomi...).
PERFIS = {
    "23021RAAEG": {"marca": "xiaomi", "brand": "Redmi", "manufacturer": "Xiaomi", "name": "tapas", "device": "tapas", "model": "23021RAAEG", "release": "13", "id": "TKQ1.220829.002", "incremental": "V14.0.5.0.TMTMIXM"},
    "Pixel 6": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "oriole", "device": "oriole", "model": "Pixel 6", "release": "13", "id": "TQ3A.230901.001", "incremental": "10750268"},
    "Pixel 7": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "panther", "device": "panther", "model": "Pixel 7", "release": "13", "id": "TQ3A.230901.001", "incremental": "10750268"},
    "SM-A107F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a10sxx", "device": "a10s", "model": "SM-A107F", "release": "9", "id": "PPR1.180610.011", "incremental": "A107FXXU4ASL1", "security_patch": "2019-12-01"},
    "SM-A202K": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a20ektt", "device": "a20e", "model": "SM-A202K", "release": "11", "id": "RP1A.200720.012", "incremental": "A202KKKS8CWA1", "security_patch": "2023-01-01"},
    "SM-A507FN": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a50sxx", "device": "a50s", "model": "SM-A507FN", "release": "11", "id": "RP1A.200720.012", "incremental": "A507FNXXS7DWD1", "security_patch": "2023-05-01"},
    "SM-A525F": {"marca": "samsung", "brand": "samsung", "manufacturer": "Samsung", "name": "a52qnsxx", "device": "a52q", "model": "SM-A525F", "release": "11", "id": "RP1A.200720.012", "incremental": "A525FXXU2AUF3", "security_patch": "2021-06-01"},
    "SM-A528B": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a52sxq", "device": "a52sxq", "model": "SM-A528B", "release": "13", "id": "TP1A.220624.014", "incremental": "A528BXXS5DWE2"},
    "SM-A546B": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a54x", "device": "a54x", "model": "SM-A546B", "release": "13", "id": "TP1A.220624.014", "incremental": "A546BXXU5AWK1"},
    "SM-A605FN": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a6pltexx", "device": "a6plte", "model": "SM-A605FN", "release": "9", "id": "PPR1.180610.011", "incremental": "A605FNXXU3BSC6", "security_patch": "2019-03-01"},
    "SM-A715F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "a71naxx", "device": "a71", "model": "SM-A715F", "release": "10", "id": "QP1A.190711.020", "incremental": "A715FXXU3ATK1", "security_patch": "2020-11-01"},
    "SM-A908B": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "r3qxx", "device": "r3q", "model": "SM-A908B", "release": "9", "id": "PPR1.180610.011", "incremental": "A908BXXU2ASK5", "security_patch": "2019-11-01"},
    "SM-G9650": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "star2qltezh", "device": "star2qltechn", "model": "SM-G9650", "release": "10", "id": "QP1A.190711.020", "incremental": "G9650ZHS7FUA1", "security_patch": "2021-01-01"},
    "SM-G965U": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "starqltesq", "device": "starqltesq", "model": "SM-G965U", "release": "10", "id": "QP1A.190711.020", "incremental": "G965USQS9FUE1"},
    "SM-G973F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "beyond1", "device": "beyond1", "model": "SM-G973F", "release": "12", "id": "SP1A.210812.016", "incremental": "G973FXXSGHWC1"},
    "SM-G975F": {"marca": "samsung", "brand": "samsung", "manufacturer": "Samsung", "name": "beyond2ltexx", "device": "beyond2", "model": "SM-G975F", "release": "11", "id": "RP1A.200720.012", "incremental": "G975FXXSBFUF3", "security_patch": "2021-07-01"},
    "SM-G988B": {"marca": "samsung", "brand": "samsung", "manufacturer": "Samsung", "name": "z3sxxx", "device": "z3s", "model": "SM-G988B", "release": "10", "id": "QP1A.190711.020", "incremental": "G988BXXU1ATCT", "security_patch": "2020-04-01"},
    "SM-J610G": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "j6primelteub", "device": "j6primelte", "model": "SM-J610G", "release": "10", "id": "QP1A.190711.020", "incremental": "J610GUBU4CTI1", "security_patch": "2020-08-01"},
    "SM-J701F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "j7veltedx", "device": "j7velte", "model": "SM-J701F", "release": "9", "id": "PPR1.180610.011", "incremental": "J701FDDU8CSK4", "security_patch": "2019-11-01"},
    "SM-M325F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "m32dd", "device": "m32", "model": "SM-M325F", "release": "11", "id": "RP1A.200720.012", "incremental": "M325FXXU3AUK1", "security_patch": "2021-11-01"},
    "SM-N950F": {"marca": "samsung", "brand": "samsung", "manufacturer": "samsung", "name": "greatltexx", "device": "greatlte", "model": "SM-N950F", "release": "9", "id": "PPR1.180610.011", "incremental": "N950FXXU5ZSAB", "security_patch": "2019-01-01"},
    "bonito": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "bonito", "device": "bonito", "model": "Pixel 3a XL", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "bramble": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "bramble", "device": "bramble", "model": "Pixel 4a (5G)", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "coral": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "coral", "device": "coral", "model": "Pixel 4 XL", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "flame": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "flame", "device": "flame", "model": "Pixel 4", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "moto g82 5G": {"marca": "motorola", "brand": "motorola", "manufacturer": "motorola", "name": "rhodep_g", "device": "rhodep_g", "model": "moto g82 5G", "release": "13", "id": "T2SRS33.72-23-2-2", "incremental": "5b05b5-7a0ef"},
    "redfin": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "redfin", "device": "redfin", "model": "Pixel 5", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "sargo": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "sargo", "device": "sargo", "model": "Pixel 3a", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
    "sunfish": {"marca": "google", "brand": "google", "manufacturer": "Google", "name": "sunfish", "device": "sunfish", "model": "Pixel 4a", "release": "11", "id": "RQ3A.211001.001", "incremental": "7641976"},
}

MARCAS = sorted({p["marca"] for p in PERFIS.values() if p.get("marca")})
# Sem marca escolhida, o sorteio fica entre estas (as que já funcionam no Waydroid).
MARCAS_PADRAO = ("samsung", "google")
