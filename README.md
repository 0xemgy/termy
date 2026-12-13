# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/0xemgy/termy/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|------------------------------------ | -------: | -------: | -------: | -------: | ------: | --------: |
| src/termy/\_\_init\_\_.py           |        0 |        0 |        0 |        0 |    100% |           |
| src/termy/\_\_main\_\_.py           |       35 |       35 |        4 |        0 |      0% |      1-49 |
| src/termy/can/\_\_init\_\_.py       |        0 |        0 |        0 |        0 |    100% |           |
| src/termy/can/bus\_load.py          |       42 |        0 |       14 |        0 |    100% |           |
| src/termy/can/stream.py             |       16 |        0 |        4 |        0 |    100% |           |
| src/termy/core/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/termy/core/commands.py          |       63 |        0 |       20 |        0 |    100% |           |
| src/termy/core/completion.py        |       73 |        0 |       30 |        0 |    100% |           |
| src/termy/core/files.py             |       14 |        1 |        4 |        1 |     89% |        13 |
| src/termy/core/history.py           |       92 |        2 |       26 |        0 |     98% |   108-109 |
| src/termy/core/project.py           |      265 |        3 |       60 |        2 |     98% |52, 154-155, 205-\>207 |
| src/termy/core/recording.py         |       90 |        0 |       18 |        1 |     99% | 63-\>exit |
| src/termy/core/scripts.py           |       40 |        1 |       14 |        1 |     96% |        42 |
| src/termy/core/snapshots.py         |       76 |        4 |       14 |        2 |     93% |69-70, 76-\>78, 78-\>75, 81-82 |
| src/termy/term/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/termy/term/parser.py            |      123 |        0 |       58 |        2 |     99% |122-\>127, 131-\>133 |
| src/termy/term/replay.py            |       26 |        0 |       14 |        0 |    100% |           |
| src/termy/term/screen.py            |      382 |        6 |      134 |       10 |     97% |81, 234, 271, 309-\>exit, 374-\>exit, 386, 415, 433, 434-\>exit, 441-\>exit |
| src/termy/term/selection.py         |       70 |        1 |       20 |        1 |     98% |        36 |
| src/termy/term/snapshot.py          |       74 |        1 |       22 |        1 |     98% |        45 |
| src/termy/transport/\_\_init\_\_.py |        2 |        0 |        0 |        0 |    100% |           |
| src/termy/transport/base.py         |       37 |        0 |        2 |        0 |    100% |           |
| src/termy/transport/can.py          |       53 |        2 |       14 |        2 |     94% |42-43, 70-\>72 |
| src/termy/transport/nets.py         |       43 |        0 |        4 |        0 |    100% |           |
| src/termy/transport/pcan.py         |      282 |       22 |       56 |        3 |     93% |51-54, 74-75, 91, 153-156, 159-162, 165, 168, 171-172, 175-177, 180, 235, 276-277, 372-\>375 |
| src/termy/transport/tcp.py          |       93 |        4 |       24 |        4 |     93% |41-\>exit, 52, 60-61, 87 |
| src/termy/ui/\_\_init\_\_.py        |        0 |        0 |        0 |        0 |    100% |           |
| src/termy/ui/can\_status.py         |      226 |       13 |       36 |        5 |     92% |110-111, 115-120, 183-\>exit, 219, 228, 304, 331-332 |
| src/termy/ui/command\_buttons.py    |      105 |        0 |       18 |        0 |    100% |           |
| src/termy/ui/command\_manager.py    |      290 |       11 |       50 |        7 |     94% |59, 63-\>65, 204-\>exit, 271-\>exit, 278-\>exit, 296-\>exit, 330-332, 349-351, 356, 359-361 |
| src/termy/ui/command\_panel.py      |      511 |       13 |      120 |       12 |     96% |149, 183, 189-\>192, 227-\>exit, 235-236, 245-\>exit, 257, 300-\>exit, 337-338, 512-513, 532, 574-576, 697-\>699, 711-\>exit |
| src/termy/ui/connection\_dialog.py  |      314 |        5 |       50 |        4 |     98% |113-\>112, 316, 318, 365, 460-461 |
| src/termy/ui/connection\_status.py  |       68 |        4 |       12 |        3 |     91% |60-\>exit, 72, 95-97 |
| src/termy/ui/controller.py          |      135 |        5 |       16 |        0 |     97% |91-93, 145-146 |
| src/termy/ui/counters.py            |       29 |        0 |       10 |        0 |    100% |           |
| src/termy/ui/dialogs.py             |      172 |        6 |        4 |        0 |     95% |80-82, 100-102 |
| src/termy/ui/fonts.py               |       17 |        4 |        2 |        1 |     74% |     17-20 |
| src/termy/ui/identifier\_box.py     |      110 |        0 |       28 |        1 |     99% | 47-\>exit |
| src/termy/ui/main\_window.py        |      768 |       51 |      172 |       26 |     90% |89-\>exit, 193-\>192, 398-\>exit, 406, 424, 427-429, 437-439, 443-445, 458-460, 479-480, 482-\>exit, 495, 508-\>510, 516, 524-\>exit, 533-\>exit, 561-566, 571, 573-\>575, 584-587, 611, 638-\>exit, 643, 647, 650-651, 661-\>exit, 669-670, 674-676, 722-\>724, 730, 747-748, 754-756, 805, 831-\>exit, 848-851, 875, 886, 955, 956-\>958 |
| src/termy/ui/player.py              |      238 |        4 |       52 |        6 |     97% |157-\>159, 205-206, 276-\>exit, 280-\>exit, 287, 292, 299-\>302 |
| src/termy/ui/script\_manager.py     |      227 |       11 |       36 |        5 |     92% |68-69, 170-\>exit, 178, 196, 200-201, 262-266, 272-\>exit, 279-\>exit |
| src/termy/ui/script\_runner.py      |       58 |        2 |       16 |        2 |     95% |    58, 65 |
| src/termy/ui/settings.py            |       68 |        1 |       12 |        1 |     98% |        45 |
| src/termy/ui/shortcuts.py           |       22 |       12 |        4 |        0 |     38% |48-63, 67-70 |
| src/termy/ui/snapshot\_menu.py      |      127 |       10 |       32 |        2 |     90% |130-\>exit, 135-141, 149-151, 163-\>exit |
| src/termy/ui/terminal\_widget.py    |      394 |        8 |       86 |        6 |     97% |74-75, 146-\>150, 235-\>234, 239-\>241, 401, 442, 444, 481-483 |
| **TOTAL**                           | **5870** |  **242** | **1312** |  **111** | **95%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/0xemgy/termy/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/0xemgy/termy/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/0xemgy/termy/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/0xemgy/termy/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2F0xemgy%2Ftermy%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/0xemgy/termy/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.