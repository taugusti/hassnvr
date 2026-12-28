# hassnvr – accepttest (specifikation)

Denne fil beskriver, hvad der testes før og efter hver release af hassnvr. Den er skrevet til at kunne læses og udvides
af Thomas. Hvert punkt har et ID (fx **D3**), som går igen i testkoden og i testrapporten.

**Regler**
- Testen køres før hver release (del 1, lokalt) og efter hver installation i Home Assistant (del 2, røgtest på det
  rigtige system). En release må ikke installeres, hvis del 1 har fejl.
- Når der tilføjes eller ændres funktionalitet, skal der tilføjes eller rettes punkter her **og** i testkoden i samme
  release. Nye punkter får næste ledige nummer i deres afsnit.
- Status pr. punkt: **[auto]** = testes automatisk, **[manuel]** = tjekkes af en person (kan ikke automatiseres
  med rimelighed), **[planlagt]** = beskrevet, men ikke implementeret endnu.

## Sådan køres testen

```
tests/acceptance/run.sh            # del 1: hele den lokale accepttest (ca. 8 min)
tests/acceptance/run.sh -k D       # kun afsnit D
```

Resultatet står i `tests/acceptance/out/report.md` (ét ✅/❌ pr. ID) med skærmbilleder og logs i samme mappe.
Del 2 (røgtest) køres af Claude efter installation med `tests/acceptance/smoke_prod.md` som tjekliste.

## Testmiljø (del 1)

Testen starter en komplet hassnvr på testmaskinen, uden rigtige kameraer og uden rigtig Home Assistant:

| Del | Erstattet af |
|---|---|
| Kameraer | Testvideoer (`harness/samples.py`): hver kamera har sin egen baggrundsfarve og en hvid "person", der bevæger sig hen over billedet. 10 fps, nøglebillede hvert 2. s, H.264. |
| go2rtc | `harness/bin/go2rtc` – de dele af go2rtc's API, hassnvr bruger (live-video, stillbillede, stream-ændringer). |
| ffmpeg/ffprobe | `harness/bin/ffmpeg`, `ffprobe` – kalder det rigtige ffmpeg, men læser testvideoen i stedet for kameraet. |
| Home Assistant | `harness/fakes.py` – websocket med entiteter, service-kald (AI Task, to-do, notifikationer) og tilstande. |
| Kameraets egen AI (ONVIF) | `harness/fakes.py` – et ONVIF-kamera, hvor testen tænder/slukker "person/bil"-AI. |
| Browser | Chrome uden skærm (Playwright), pc-størrelse 1400×900 og telefon 390×800 / 800×360. |

Testkameraer:

| ID | Navn | Type | Farve | Optager | Hændelseskilder |
|---|---|---|---|---|---|
| indkorsel | Indkørsel | Milesight | blå | ved hændelser | `binary_sensor.test_pir` (bevægelse), kameraets AI (ONVIF), nummerplader |
| have | Have | Hikvision | grøn | hele tiden | `binary_sensor.test_have` (person) |
| dor | Dør | Reolink | rød | hele tiden | – |
| offline | Offline | Milesight | – | hele tiden | – (kameraet svarer ikke) |

Farverne bruges til at kontrollere, at et billede kommer fra det rigtige kamera (en tidligere fejl byttede rundt på
kameraer). Den bevægelige "person" bruges til at kontrollere, at video faktisk bevæger sig (ikke stillbilleder).

Ved alle browser-tests gælder desuden: **ingen JavaScript-fejl** på siden (testen fejler ellers).

---

## Del 1 – lokal accepttest

### A. Opstart og grundfunktioner
- **A1** [auto] hassnvr svarer, viser versionsnummer og har de 4 testkameraer.
- **A2** [auto] De 3 virkende kameraer melder "optager", Offline melder fejl med en dansk forklaring.
- **A3** [auto] Kameratjekket finder codec og opløsning for de virkende kameraer (h264 640×360).
- **A4** [auto] Kameraer der optager "hele tiden" får nye optagelser (segmenter) løbende; filerne kan hentes.
- **A5** [auto] Billedrate og nøglebilleder måles (10 fps, nøglebillede hvert 2 s).

### B. Videovæg (live)
- **B1** [auto] Væggen viser ét felt pr. aktivt kamera med kameraets navn.
- **B2** [auto] Live-billeder kommer frem på alle virkende kameraer, og hvert felt viser **det rigtige kamera** (farve).
- **B3** [auto] Live-billedet opdateres jævnt: mindst 4 billeder/s pr. kamera på pc.
- **B4** [auto] Offline-kameraet viser en besked i stedet for et billede.
- **B5** [auto] Avanceret: ét klik vælger et kamera (markeres), et nyt klik fravælger det.
- **B6** [auto] Dobbeltklik og ⤢ åbner kameraet forstørret.

### C. Tidslinje (væg og forstørret)
- **C1** [auto] Tidslinjen viser ±12 timer omkring markøren, når siden åbnes.
- **C2** [auto] Zoom med musehjulet ændrer tidsrummet; tidspunkterne er runde (fx hele timer, kvarter).
- **C3** [auto] Træk i tidslinjen flytter tiden bagud (afspilning af optagelser), og "● Live" går tilbage til live.
- **C4** [auto] Optagede perioder og hændelser hentes og tegnes for det viste tidsrum.
- **C5** [auto] −10s / +10s flytter tiden 10 sekunder.
- **C6** [auto] ⏮ / ⏭ hopper til forrige/næste hændelse.
- **C7** [auto] Når væggen viser en optagelse, viser hvert felt et billede fra det rigtige kamera på det tidspunkt.
- **C8** [auto] Minutter uden hændelse på et kamera der optager "ved hændelser" vises ikke som optaget.

### D. Forstørret kamera ("zoom")
- **D1** [auto] Live: rigtig video, der bevæger sig (billeder tælles), mærket viser "● LIVE", knappen viser ⏸.
- **D2** [auto] Pause fryser live-billedet ("LIVE (pause)"), ▶ går tilbage til live.
- **D3** [auto] Afspilning af en optagelse: video starter inden for 8 s, bevæger sig (mindst 5 billeder/s), viser det
  rigtige kamera, og uret følger videoen (ikke længere end ±3 s fra det forventede).
- **D4** [auto] Afspilning fortsætter over grænsen mellem to optagelser (segmenter).
- **D5** [auto] Hastighed 2× afspiller ca. dobbelt så hurtigt.
- **D6** [auto] "← Tilbage" (og Esc) går tilbage til væggen.
- **D7** [auto] ⬇ henter det aktuelle klip (svarer med en videofil).
- **D8** [auto] Dyb link `#play=<kamera>@<tid>` åbner kameraets optagelse ved tidspunktet.
- **D9** [auto] 👍/👎 på videoen ved en hændelse gemmer markeringen på hændelsen (og kan fjernes igen).
- **D10** [auto] Mangler en optagelsesfil (slettet), springer afspilningen videre i stedet for at gå i stå.
- **D11** [manuel] Fuld skærm (⛶ / F) og at knapper/tidslinje bliver synlige, når der er plads.
- **D12** [manuel] H.265-kameraer på en browser uden/langsom H.265 skifter selv til H.264 (kræver rigtige kameraer).

### E. Hændelser-siden
- **E1** [auto] Hændelser vises som kort med kamera, type, tid og billede.
- **E2** [auto] Filtrene kamera, type, markering og tidsrum virker.
- **E3** [auto] Klik på en hændelse åbner kameraet forstørret ved hændelsen, og "← Tilbage" går tilbage til Hændelser.

### F. Indstillinger
- **F1** [auto] Versionsnummer øverst, "Visning for mig" (Enkel/Avanceret), lager med bjælke.
- **F2** [auto] Kamerakort med billede, navn, IP, type, codec/opløsning og optagestatus; Offline med fejl i rødt.
- **F3** [auto] Tilføj kamera: "Vis billede" viser et billede; "Gem" gemmer og kameraet kommer på væggen.
- **F4** [auto] Ret kamera (navn) – ændringen slår igennem uden at de andre kameraer stopper med at optage.
- **F5** [auto] To kameraer med samme IP afvises med en forståelig besked.
- **F6** [auto] Slet kamera fjerner det fra væggen og listen.
- **F7** [auto] Kodeord sendes aldrig tilbage til browseren.
- **F8** [auto] Mister NVR'en forbindelsen til Home Assistants hændelser, vises en rød advarsel øverst.

### G. Hændelseskilder
- **G1** [auto] En Home Assistant-sensor (`binary_sensor.test_have` → on) giver en hændelse med den rigtige type
  ("person") og et billede fra det rigtige kamera; hændelsen afsluttes når sensoren går off.
- **G2** [auto] Kameraets egen AI (ONVIF) giver en "kamera-AI"-hændelse, som afsluttes når AI'en slutter.
- **G3** [auto] Kamera der optager "ved hændelser": optagelsen omkring hændelsen bevares og kan afspilles.
- **G4** [auto] Nummerplader: ved en hændelse på Indkørsel sendes 3 billeder til AI Task; en fremmed plade lægges i
  to-do-listen, en af husstandens egne plader gør ikke.
- **G5** [auto] Højst ét nummerpladetjek pr. kamera pr. 20 s.
- **G6** [auto] Når et kamera holder op med at virke, sendes en Home Assistant-notifikation "x af y kameraer virker".

### H. Enkel visning (Rikke)
- **H1** [auto] Visningen følger Home Assistant-brugeren (Enkel for én bruger, Avanceret for en anden).
- **H2** [auto] Enkel: væggen viser kun live, ingen tidslinje eller knapper.
- **H3** [auto] Enkel: ét klik åbner kameraet forstørret i live; knapper og tidslinje er synlige; ⏮/⏭ findes.
- **H4** [auto] Enkel: "← Tilbage" går altid tilbage til live-væggen.

### I. Telefon
- **I1** [auto] Portræt 390×800: væggen har ingen vandret rulning, felterne er synlige.
- **I2** [auto] Portræt, forstørret, Enkel: hele billedet vises, knaprækken passer på én linje, siden drejes ikke.
- **I3** [auto] Portræt, forstørret, Avanceret: siden drejes til liggende visning (når appen ikke selv kan dreje).
- **I4** [auto] Liggende 800×360: knapper og tidslinje er inden for skærmen.
- **I5** [manuel] Home Assistant-appen på Android og iPhone: live, forstørret og afspilning virker.

**Zoom skal fylde mest muligt.** I forstørret visning skal videobilledet (målt inden for elementet, med kameraets
eget format) være mindst 90 % af det største billede skærmen tillader, når knapper og tidslinje stadig skal være
synlige (skærmen minus den stribe de fylder).
- **I6** [auto] Pc 1400×900, Enkel og Avanceret.
- **I7** [auto] Telefon portræt 390×800, Enkel (siden drejes ikke; billedet fylder bredden).
- **I8** [auto] Telefon portræt 390×800, Avanceret (siden drejes; billedet bruger hele skærmens højde).
- **I9** [auto] Telefon liggende 800×360, Enkel og Avanceret, både live og afspilning.

### J. Generelt
- **J1** [auto] Ingen JavaScript-fejl på nogen side (gælder alle browser-tests).
- **J2** [auto] Siden reagerer: skift mellem Video, Hændelser og Indstillinger tager under 2 s.
- **J3** [auto] hassnvr's log har ingen Python-fejl (Traceback) efter testkørslen.

### M. Lokal adgang (kun Kameraer skifter til det lokale net)
Hjemme via Nabu Casa åbner Kameraer-siden sig selv alene på NVR'ens egen port på det lokale net
(`http://<HA's adresse>:8098`). Resten af Home Assistant, andre faner og HA-appen bliver på deres adresse. Porten kræver
en login-cookie, som kun kan fås med en engangsbillet fra Kameraer-siden i Home Assistant.
- **M1** [auto] Den lokale port svarer 401 uden login (side, API, optagelser, live); billetten kan kun hentes via
  Home Assistant og kun af en HA-bruger.
- **M2** [auto] Billetten virker én gang og giver en cookie; en forfalsket billet afvises, og en billet kan ikke bruges
  som cookie.
- **M3** [auto] Cookien er HttpOnly/SameSite; den lokale side kender HA-brugeren (Enkel/Avanceret følger med) og den
  Nabu Casa-adresse, man kom fra.
- **M4** [auto] Hjemme via Nabu Casa: besked med "Bliv her", og efter 3 s går kun Kameraer-siden til den lokale port
  (videovæggen virker der). Ude: intet skift.
- **M5** [auto] På den lokale side: knap "Home Assistant" tilbage, og når det lokale net forsvinder (man går
  hjemmefra), går siden selv tilbage til Nabu Casa-adressen inden for ca. 10 s.
- **M6** [auto] Home Assistant-appen skifter ikke (den har sit eget skift mellem lokal og ekstern adresse).
- **M7** [manuel] På en rigtig telefon/pc: hjemme via Nabu Casa → lokal side; gå ud af wifi → tilbage til Nabu Casa.

### K. Vemmingbund (Foscam- og ONVIF-kameraer, fra 0.17.0)
Testmiljøet har to ekstra kameraer, som testen selv tilføjer via Indstillinger: et Foscam-kamera (orange,
127.0.0.6, bevægelse via kameraets CGI) og et ONVIF-kamera (turkis, 127.0.0.7, som oplyser tre strømme: 1920×1080,
640×360 og en 320×180 der ikke giver video).
- **K1** [auto] Foscam-kamera kan tilføjes som type Foscam, optager og vises på væggen (rigtig farve).
- **K2** [auto] Er bevægelsesdetektering slået fra i Foscam-kameraet, står det på kamerakortet og i kameraets
  formular; knappen "Slå bevægelse til" slår den til i kameraet (og udfylder en tom tidsplan), hvorefter status er
  "forbundet".
- **K3** [auto] Bevægelse i Foscam-kameraet giver en "bevægelse"-hændelse, som afsluttes når bevægelsen stopper.
- **K4** [auto] Forkert kodeord på Foscam giver fejlen "forkert brugernavn eller kodeord"; kodeordet står aldrig i
  svar til browseren eller i loggen.
- **K5** [auto] ONVIF-kamera: adresserne hentes fra kameraet, men med den IP-adresse vi kender; den største strøm
  bliver hovedstrøm.
- **K6** [auto] ONVIF: en delstrøm der ikke giver video springes over; den mindste der virker bruges på væggen.
- **K7** [auto] Et kamera der er slået fra, testes også ved Gem (fejlen vises), og der står at det ikke optager.
- **K9** [auto] Foscam: følsomheden vises med kameraets egne trin (Lavest … Høj) og kan gemmes i kameraet.
- **K10** [auto] ONVIF: følsomheden (0–100) læses fra kameraet og kan gemmes i kameraet.

**Vemmingbund har ingen NUC og dermed ingen AI-detektor.** Hændelser kommer kun fra kameraerne selv (Foscam-bevægelse,
ONVIF-kameraets bevægelsesalarm via en HA-sensor). Det dækkes af K3, K11 og K12:
- **K11** [auto] Uden AI-detektor: et Foscam-kamera, der optager ved hændelser, viser og gemmer kun optagelsen omkring
  kameraets egen bevægelse.
- **K12** [auto] Forsvinder AI-detektoren (dens sensor bliver "unavailable", fx når NUC'en er slukket), laves der
  ingen hændelse, optagelsen fortsætter, og hændelser kommer igen, når sensoren er tilbage.
- **K13** [auto] Kameraer, der har kodeordet inde i RTSP-adressen (fx `/user=…_password=…_channel=…`, som Vemmingbunds
  terrassekamera): kodeordet sendes aldrig til browseren og står ikke i loggen, og den rigtige adresse bevares, når
  kameraet gemmes fra formularen.
- **K14** [auto] Foscam: blinde zoner klikkes af i kameraets gitter (10×10) oven på billedet fra det rigtige kamera,
  gemmes i kameraet uden at ændre andre indstillinger, vises igen bagefter og kan fjernes.
- **K15** [auto] ONVIF: blinde zoner kan trækkes op og gemmes i kameraets eget gitter (22×18); følsomheden er uændret.
- **K16** [auto] Alle felter kan ikke gøres blinde, "Fortryd" virker, og et kamera uden zoner viser stadig følsomheden.
- **K17** [auto] Telefon: zone-billedet passer i skærmens bredde, og et tryk skifter et felt.
- **K18** [manuel] På et rigtigt kamera: gå gennem en blind zone (ingen hændelse) og uden for den (hændelse).
- **K8** [manuel] `cache_in_ram` slået til (Vemmingbund, SD-kort): optagelser kommer stadig på lageret, og
  hukommelsen fyldes ikke op (tjekkes i røgtesten på Vemmingbund).

### N. Kameraernes ur (tiden i billedet)
- **N1** [auto] Et Foscam-kamera uden internet, hvis ur er flere år bagud, får selv den rigtige tid; dato- og tidsformat
  bevares.
- **N2** [auto] ONVIF-kamera: et ur der går over 5 s forkert rettes, et ur der passer røres ikke.
- **N3** [auto] Kamerakortet viser hvornår uret er sat, og hvor meget det gik forkert.
- **N4** [auto] Beholder kameraet ikke tiden, vises det på kortet, og optagelsen fortsætter.
- **N6** [auto] Reolink ignorerer tiden over ONVIF; uret sættes via kameraets eget API, og tidszone, sommertid og
  datoformat bevares.
- **N5** [manuel] Tiden i selve billedet er rigtig på hver kameratype (røgtest L15), også efter skift til sommertid.

---

## AI-detektoren (NUC)
AI-detektoren har sin egen accepttest i repoet `taugusti/hassnvr-AIdetektor` (`tests/acceptance/SPEC.md`, punkterne
NA–ND og røgtest L-N1–L-N10). Her i hassnvr testes kun det, hassnvr ser af den: almindelige HA-sensorer (G1, K12).

## Del 2 – røgtest på det rigtige system (efter installation)

Se `smoke_prod.md`. Køres på begge Home Assistant-systemer, hvor hassnvr er installeret (Omøvænget og
Vemmingbund). Kort: version passer, alle kameraer (undtagen kendte offline) optager, hændelseslytter og
kamera-AI er forbundet, nye optagelser de sidste 5 min, et klip kan hentes, ingen fejl i loggen siden start.

## Ændringslog for testen
- 2026-12-28: første version (A–K).
- 2026-12-28: M1–M7 (kun Kameraer skifter til lokal adresse).
- 2026-12-28: K11–K13 (Vemmingbund uden AI-detektor, kodeord i RTSP-adressen).
- 2026-12-28: I6–I9 (zoom fylder skærmen på pc og telefon, portræt og liggende). K dækker Vemmingbund-ændringerne i 0.17.0–0.18.0.
- 2026-12-28: N1–N5 og L15 (kameraernes ur, 0.21.0). N6 (Reolink, 0.21.1).
- 2026-12-28: K14–K18 og L14 (blinde zoner, 0.19.0). D3 måler nu inde i én optagelse; den fejlede tilfældigt ved filskift
  (også i 0.18.2). Filskiftet testes i D4.
