# Smart Toilet BLE - Home Assistant Integration

Intégration Home Assistant pour contrôler vos WC intelligents via BLE. Supporte les protocoles
**DM**, **SKS** et **Hegii (恒洁)**.

## Fonctionnalités

- **Configuration via UI** (pas de YAML)
- **Scan BLE et découverte automatique**
- **Reconnexion automatique** via `bleak-retry-connector`
- **3 protocoles** : DM (`DM Toilet Control v1.0.6`), SKS (`com.sks.toilet v1.1.3`) et Hegii (`恒洁云`, avec retour d'état réel)
- **Lumière ambiante** RGB + luminosité + 7 modes, en une seule trame BLE
- **UI multilingue** : français, anglais et chinois simplifié (`fr` / `en` / `zh-Hans`)
- **Section Configuration** dans HA pour ranger les réglages avancés à part

## Modèles supportés

| Modèle | Protocole | App d'origine |
|--------|-----------|---------------|
| DM Smart Toilet | DM (`0xAA`, 8 octets fixes) | DM Toilet Control |
| SKS Smart Toilet | SKS (`0x33`, taille variable) | com.sks.toilet |
| Hegii Smart Toilet | Hegii (`0xAA`, `0x2E00/0x2E10/0x2E11`) | 恒洁云 |

## Installation

1. HACS > Integrations > "..." > Custom repositories
2. Ajouter `https://github.com/rafal83/ha-smart-toilet-ble` (catégorie : Integration)
3. Installer "Smart Toilet BLE"
4. Redémarrer HA
5. Paramètres > Appareils & services > Ajouter une intégration > "Smart Toilet BLE"
6. Choisir le modèle et entrer/scanner l'adresse MAC

## Entités créées

### DM Smart Toilet (DM)

- 1 light (lumière ambiante : RGB + brightness + modes)
- 1 select (mode de lumière)
- 15 boutons d'action (Power, Flush, Wash, Cover, Ring, etc.)
- 16 boutons +/− en Configuration (Volume, Radar, Flush Time, Forces, etc.)
- 6 switches en Configuration (Auto Flush, Auto Foam, Aging Mode, Virtual Seat, User 1/2)
- 5 sliders (températures, pression, position)
- 1 capteur (connexion)

### SKS Smart Toilet

- 19 boutons (Wash variantes, Lights, Aroma, Sterilization, Flush, etc.)
- 4 switches Contrôles (Foam, Blow Dry, Cover, Ring)
- 20 switches Configuration (Auto Aroma, Auto Foam, Radar, Foot Sensor, Buzzer, Display, etc.)
- 12 sliders (6 Contrôles + 6 Configuration)
- 1 capteur (connexion)

### Hegii Smart Toilet (恒洁)

- 16 boutons (Flush, Stop, Cover / Ring / Close Cover, Wash variantes, Blow Dry, Night Light Trigger, Foam, Nozzle Clean, Refresh)
- 3 switches Contrôles (Ambient Light, Energy Saving, Auto Night Light)
- 13 switches Configuration (Auto Open Cover, Auto Flush, Smart Seat Temp, Electrolyzed Water, Deodorizer, Silent Mode inversé, etc.)
- 6 sliders (températures, pression, position, radar)
- 17 capteurs (connexion `Standby` / `Disconnected`, températures réelles, jours, chasses, erreur, modèle + diagnostics désactivés par défaut)

## Limitations

- **DM (unidirectionnel)** : le firmware ne renvoie aucune notification BLE. Les actions ponctuelles sont des **boutons** et les switches restants utilisent `assumed_state`.
- **Hegii** : vérifié matériellement sur `H5_HCE890A01` (Main `V115` / Recv `V108`), catalogue best-effort de 195 modèles ; sessions ouvertes à la demande pour libérer la connexion mobile.

## Prérequis

- Home Assistant 2024.11.0+
- Adaptateur BLE local ou ESPHome `bluetooth_proxy`
- Adresse MAC du WC
- Téléphone non connecté en BLE au WC en parallèle

## Support

- **Issues** : [GitHub Issues](https://github.com/rafal83/ha-smart-toilet-ble/issues)
- **Logs** : Paramètres > Système > Logs > filtrer sur `smart_toilet_ble`

## License

MIT License
