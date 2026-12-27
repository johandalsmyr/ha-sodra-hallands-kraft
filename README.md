# Södra Hallands Kraft för Home Assistant

Hämtar elförbrukning per timme från Mina sidor. Inofficiell, inte kopplad till Södra Hallands Kraft.

## Installera

1. Kopiera mappen `custom_components/sodra_hallands_kraft` till `config/custom_components/` i Home Assistant.
2. Starta om Home Assistant.
3. Gå till Inställningar → Enheter och tjänster → Lägg till integration → Södra Hallands Kraft.
4. Ange kundnummer och lösenord till Mina sidor. BankID fungerar inte.

Kräver Home Assistant 2025.11 eller senare.

## Energipanelen

Lägg till statistiken **Elförbrukning …** under Inställningar → Instrumentpaneler → Energi → Elnätsförbrukning.
Första hämtningen tar med historik från avtalets start, högst två år.

## Sensorer

- **Senaste dygnet**: kWh för det senaste kompletta dygnet, med datum som attribut
- **Denna månad**: kWh hittills
- **Data till och med**: hur långt portalen har levererat

## Begränsningar

- Värdena kommer dagen efter. Portalen har ingen realtidsdata.
- Bara den anläggning som Mina sidor visar som standard hämtas, och bara förbrukning, inte produktion.
- Vid övergången till vintertid lämnar portalen 24 värden för ett dygn på 25 timmar.
- Portalens anrop är odokumenterade och kan ändras. Captcha eller tvåstegsverifiering stoppar inloggningen.
- Vid fel lösenord slutar integrationen försöka tills du loggar in igen, så att kontot inte låses.

## Test

    pip install pytest-homeassistant-custom-component
    pytest
