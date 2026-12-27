# PS1noPSP

GUI em Python + Tkinter para converter imagens de jogos de PS1 do próprio
usuário em `EBOOT.PBP` para PSP, sem terminal.

## Dependência: pop-fe

A conversão em si é feita pelo **pop-fe**, projeto de terceiros que **não**
é versionado neste repositório:

- Repositório: https://github.com/sahlberg/pop-fe
- Licença: LGPL-2.1

Para buildar o AppImage, baixe o pop-fe do repositório oficial e coloque-o
em `bundle/pop-fe/` (a GUI espera encontrá-lo empacotado nesse caminho,
conforme `PS1noPSP.spec`). Todos os créditos da conversão são do pop-fe;
este app é só a interface gráfica em volta dele.

## Build

PyInstaller com `PS1noPSP.spec`, depois empacotar como AppImage.
Os binários não ficam neste repositório.
