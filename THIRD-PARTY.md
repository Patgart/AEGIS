# Third-party parts of the container image

AEGIS itself is licensed under AGPL-3.0-only, see the file `LICENSE`. Its source code is at <https://github.com/Patgart/AEGIS>.

The image also contains the following parts, all unchanged. Each keeps its own licence.

| Part | Licence | Licence text in the image | Source code |
| --- | --- | --- | --- |
| Python packages, listed with their versions in [requirements.txt](https://github.com/Patgart/AEGIS/blob/main/requirements.txt) | MIT, BSD, ISC, Apache-2.0, PSF, MPL-2.0 (certifi, publicsuffix2, publicsuffixlist, tqdm), GPL-3.0-or-later (html2text) | `/app/lib/python3.15/site-packages/*/` | <https://pypi.org>, under the name and version of the package |
| Python | PSF-2.0 | `/usr/local/lib/python3.15/LICENSE.txt` | <https://www.python.org/downloads/source/> |
| Fonts Barlow, Barlow Semi Condensed and Overpass Mono, the Latin part | OFL-1.1 | `/app/lib/python3.15/site-packages/aegis/static/OFL-*.txt` | <https://github.com/jpt/barlow>, <https://github.com/RedHatOfficial/Overpass> |
| Debian packages | several, among them GPL and LGPL | `/usr/share/doc/*/copyright` | <https://snapshot.debian.org> |

**IP address data powered by [IPinfo](https://ipinfo.io).** The IPinfo Lite database is part of the package parsedmarc and is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

**Public Suffix List** by Mozilla, part of publicsuffixlist and publicsuffix2, is licensed under [MPL-2.0](https://mozilla.org/MPL/2.0/). Source: <https://publicsuffix.org>.
