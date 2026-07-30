# Plan for å holde DDCcontrol-nettsiden oppdatert

Dette notatet oppsummerer en analyse av repoene under
`/home/ltsb/git/ddccontrol` og foreslår en praktisk løsning for å modernisere
`ddccontrol.github.io`.

## Implementeringsstatus

Planen ble implementert 13. juli 2026:

- nettstedet bygges nå fra templates med en liten Python/Jinja-generator,
- siste publiserte GitHub-releaser sjekkes ut som eksakte tags,
- release-notater og nedlastbare assets hentes fra GitHub Release API,
- DocBook-dokumentasjonen bygges og publiseres under både `latest` og
  versjonsnummeret,
- monitoroversikten genereres fra alle XML-profilene i `ddccontrol-db`,
- den gamle siden bevares under `/legacy/`,
- Pages-workflowen kjører ved push, manuelt, daglig og ved
  `repository_dispatch`,
- release-workflowene i begge kilderepoene sender rebuild-signal når
  `WEBSITE_DISPATCH_TOKEN` er konfigurert.

Den eneste operative konfigurasjonen som gjenstår etter merge, er å opprette
`WEBSITE_DISPATCH_TOKEN` i `ddccontrol` og `ddccontrol-db`. En daglig
schedule fungerer som fallback dersom tokenet mangler eller et dispatch feiler.

## Status

`ddccontrol.github.io` er i dag en statisk nettside importert fra den gamle
SourceForge-siden. Innholdet er i stor grad hardkodet til 2005/2006, blant
annet med referanser til CVS, versjon `0.4.2` og gamle dokumentasjonskopier.
Repoet har en moderne GitHub Pages-workflow, men selve innholdet oppdateres
ikke automatisk.

De relevante repoene er:

- `ddccontrol`: hovedprosjektet. Bruker `release-please`, har moderne
  `README.md`, `CHANGELOG.md` og DocBook-kilde i `doc/*.xml`. Siste lokale tag
  under analysen var `3.1.2`.
- `ddccontrol-db`: monitor-databasen. Bruker datobaserte releaser og har
  GitHub Actions for prepare/publish release. Har dokumentasjon i Markdown,
  blant annet `doc/how-to-add-a-monitor.md`, og monitorprofiler i
  `db/monitor/*.xml`. Siste lokale tag under analysen var `20260702`.
- `debian-ddccontrol`: Debian-pakkesporing. Nyttig som installasjonsstatus,
  men bør ikke være primær kilde for nettsiden.
- `fedora-ddccontrol`: Fedora-pakkesporing. Nyttig som lenke/status, men ikke
  som innholdskilde for hovedsiden.
- `mailing-list-archive`: historisk arkiv. Bør eventuelt lenkes fra en
  arkivside.

## Anbefalt løsning

Gjør `ddccontrol.github.io` til en generert statisk side der kildene er små
templates og scripts, og der versjonsfølsomt innhold hentes fra `ddccontrol` og
`ddccontrol-db`.

### 1. La nettsiderepoet være sentral aggregator

Behold GitHub Pages-deploy i `ddccontrol.github.io`, men erstatt dagens
manuelle HTML med en enkel statisk build. Gode alternativer er:

- `MkDocs`, hvis hovedfokuset skal være dokumentasjon.
- `Hugo`, hvis siden skal ha mer klassisk prosjektside-struktur.
- En liten Python/Jinja-generator, hvis prosjektet vil ha færrest mulig
  avhengigheter og full kontroll over output.

Bygget bør produsere statisk HTML som deployes via GitHub Pages artifact.

### 2. Hent release-data automatisk

Nettsiden bør generere versjonsfølsomme seksjoner fra GitHub-data, ikke fra
hardkodet HTML.

For `ddccontrol` bør den hente:

- siste GitHub release/tag,
- release notes eller relevant del av `CHANGELOG.md`,
- lenker til release assets og kildearkiv,
- lenke til hovedrepo og issue tracker.

For `ddccontrol-db` bør den hente:

- siste datobaserte release/tag,
- release notes,
- lenker til database-arkiv,
- antall monitorprofiler og eventuelt siste endrede profiler.

Nettsiden bør også ha `workflow_dispatch` og en periodisk `schedule` som
fallback, slik at siden kan bygges på nytt selv om en release-trigger feiler.

### 3. Trigger nettsidebygg ved nye releaser

Release-workflowene i kilde-repoene bør trigge en rebuild av
`ddccontrol.github.io` etter vellykket release.

Foreslått flyt:

```text
ddccontrol release created
  -> upload tarball/docs
  -> repository_dispatch to ddccontrol.github.io

ddccontrol-db release created
  -> upload db tarballs
  -> repository_dispatch to ddccontrol.github.io

ddccontrol.github.io workflow
  -> checkout website
  -> checkout ddccontrol latest tag/master
  -> checkout ddccontrol-db latest tag/master
  -> generate site
  -> deploy GitHub Pages artifact
```

Dette krever en GitHub App-token eller PAT med tilgang til
`ddccontrol.github.io`. `GITHUB_TOKEN` fra ett repo kan normalt ikke trigge en
workflow i et annet repo.

### 4. Generer dokumentasjon fra kilde

`ddccontrol` har allerede dokumentasjonsbygg i `doc/Makefile.am`, inkludert
målene `publish` og `publish-release`.

Nettsidebygget kan enten:

- sjekke ut siste `ddccontrol`-tag og kjøre DocBook-build for
  `/doc/<version>/`, samt bygge `master` som `/doc/latest/`, eller
- la `ddccontrol` release-workflowen bygge dokumentasjonen og publisere den som
  release asset, slik at nettsiden bare laster ned ferdig dokumentasjon.

Det siste alternativet er mest reproduserbart, fordi release-dokumentasjonen da
bygges samtidig med release-artifaktene.

### 5. Generer database-sider fra `ddccontrol-db`

`ddccontrol-db` bør drive egne nettsider for databaseinnhold:

- bruk `README.md` og `doc/how-to-add-a-monitor.md` som dokumentasjonssider,
- generer en "Supported monitors"-side fra `db/monitor/*.xml`,
- vis Plug and Play ID, monitor-navn og om profilen er spesifikk eller
  generisk,
- lenk til GitHub for å sende inn nye monitorprofiler.

Dette gir mer verdi enn den gamle statiske dokumentasjonen, og reduserer faren
for at støttelisten blir utdatert.

### 6. Behold gammel side som arkiv

Eksisterende historiske sider bør ikke slettes uten videre. Flytt dem heller
til for eksempel `/legacy/`, og legg inn redirects for gamle paths som kan være
lenket fra eksterne sider.

Hovedsiden bør deretter vise moderne prosjektstatus:

- hva DDCcontrol er,
- hvordan installere,
- siste `ddccontrol` release,
- siste `ddccontrol-db` release,
- lenker til dokumentasjon,
- lenker til database-bidrag,
- lenker til GitHub issues og release-sider.

## Første implementasjonssteg

1. Velg generator for `ddccontrol.github.io`.
2. Legg inn en build-workflow som kan kjøres manuelt og på schedule.
3. Lag templates for forside, nedlasting, dokumentasjon og database.
4. Hent release-metadata fra GitHub API eller `gh`.
5. Bygg `ddccontrol`-dokumentasjon fra siste release.
6. Generer monitoroversikt fra `ddccontrol-db/db/monitor/*.xml`.
7. Flytt gammel HTML til `/legacy/` og legg inn redirects.
8. Legg inn `repository_dispatch` fra release-workflowene i `ddccontrol` og
   `ddccontrol-db`.

## Konklusjon

Den mest robuste løsningen er å la `ddccontrol.github.io` være én sentral
publiseringspipeline, mens `ddccontrol` og `ddccontrol-db` bare publiserer
releases og sender et rebuild-signal. Da blir nettsiden oppdatert automatisk ved
nye versjoner av både programmet og databasen, samtidig som historisk innhold
kan bevares som arkiv.
