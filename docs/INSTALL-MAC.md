# Installer YouTube to Premiere Pro sur Mac

*[English version below](#install-youtube-to-premiere-pro-on-a-mac)*

L'app n'est plus signée auprès d'Apple : cette signature oblige à payer un abonnement développeur chaque année. macOS bloque donc le fichier `.pkg` quand on l'ouvre depuis le navigateur. Voici deux façons de l'installer. **La première est la plus simple.**

Il faut un Mac Apple Silicon (M1 ou plus récent). Les Mac Intel ne sont pas pris en charge.

## Méthode 1 : une commande (recommandée)

1. Quitte Premiere Pro.
2. Ouvre l'app **Terminal** (Cmd + Espace, tape `Terminal`, puis Entrée).
3. Colle cette ligne et appuie sur Entrée :

   ```bash
   /bin/bash -c "$(curl -fsSL https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/install-mac.sh)"
   ```

4. Tape le mot de passe de ton Mac quand il est demandé, puis Entrée. Rien ne s'affiche pendant la frappe, c'est normal.
5. Quand `Done` s'affiche, ouvre Premiere Pro, puis **Fenêtre > Extensions > YouTube to Premiere Pro**.

La commande télécharge la dernière version depuis ce dépôt GitHub et l'installe. Tu peux [lire le script](../tools/install-mac.sh) avant de le lancer. **Pour mettre à jour, relance la même commande.**

## Méthode 2 : sans le Terminal

1. Quitte Premiere Pro.
2. Télécharge [YouTubetoPremiere-macOS.pkg](https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/YouTubetoPremiere-macOS.pkg).
3. Double-clique dessus. macOS affiche un avertissement : clique sur **Terminé** (surtout pas sur « Placer dans la corbeille »).
4. Ouvre **Réglages Système > Confidentialité et sécurité** et descends jusqu'à **Sécurité**.
5. À côté du message sur `YouTubetoPremiere-macOS.pkg`, clique sur **Ouvrir quand même**, puis confirme avec ton mot de passe. Ce bouton ne reste qu'environ une heure après l'étape 3 : s'il n'est pas là, recommence l'étape 3.
6. Suis l'installateur, puis ouvre Premiere Pro.

## En cas de problème

| Problème | Solution |
| --- | --- |
| Pas de bouton « Ouvrir quand même » | Double-clique à nouveau sur le `.pkg`, puis retourne dans les réglages. Sinon, utilise la méthode 1. |
| `Premiere Pro is open` | Quitte Premiere Pro (Cmd + Q), puis relance la commande. |
| `This version needs an Apple Silicon Mac` | Ton Mac est un modèle Intel, non pris en charge. |
| L'extension n'apparaît pas dans Premiere Pro | Quitte complètement Premiere Pro (Cmd + Q) et rouvre-le. |
| Mac d'entreprise ou d'école | L'administrateur peut interdire ces installations : demande-lui. |

N'installe l'app que depuis cette page ou les liens ci-dessus. Besoin d'aide ? [Discord](https://discord.gg/s2gfM3w47y).

## Désinstaller

```bash
sudo rm -rf "/Library/Application Support/Adobe/CEP/extensions/com.selgy.youtubetopremiere"
```

---

# Install YouTube to Premiere Pro on a Mac

The app is no longer signed with Apple, because that requires a paid developer subscription every year. macOS therefore blocks the `.pkg` file when you open it from a browser. There are two ways to install it. **The first one is the easiest.**

You need an Apple Silicon Mac (M1 or newer). Intel Macs are not supported.

## Method 1: one command (recommended)

1. Quit Premiere Pro.
2. Open the **Terminal** app (Cmd + Space, type `Terminal`, press Return).
3. Paste this line and press Return:

   ```bash
   /bin/bash -c "$(curl -fsSL https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/install-mac.sh)"
   ```

4. Type your Mac password when asked, then press Return. Nothing shows while you type, which is normal.
5. When you see `Done`, open Premiere Pro, then **Window > Extensions > YouTube to Premiere Pro**.

The command downloads the latest version from this GitHub repository and installs it. You can [read the script](../tools/install-mac.sh) before running it. **To update, run the same command again.**

## Method 2: without Terminal

1. Quit Premiere Pro.
2. Download [YouTubetoPremiere-macOS.pkg](https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/YouTubetoPremiere-macOS.pkg).
3. Double-click it. macOS shows a warning: click **Done** (not "Move to Trash").
4. Open **System Settings > Privacy & Security** and scroll down to **Security**.
5. Next to the message about `YouTubetoPremiere-macOS.pkg`, click **Open Anyway**, then confirm with your password. The button only stays for about an hour after step 3: if it is missing, repeat step 3.
6. Follow the installer, then open Premiere Pro.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| No "Open Anyway" button | Double-click the `.pkg` again, then go back to the settings. Otherwise use method 1. |
| `Premiere Pro is open` | Quit Premiere Pro (Cmd + Q), then run the command again. |
| `This version needs an Apple Silicon Mac` | Your Mac is an Intel model, which is not supported. |
| The extension is missing in Premiere Pro | Quit Premiere Pro completely (Cmd + Q) and open it again. |
| Work or school Mac | Your administrator may block these installs: ask them. |

Only install the app from this page or the links above. Need help? [Discord](https://discord.gg/s2gfM3w47y).

## Uninstall

```bash
sudo rm -rf "/Library/Application Support/Adobe/CEP/extensions/com.selgy.youtubetopremiere"
```
