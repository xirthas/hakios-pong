# HakiOS для Nothing Phone (2)

Внешний пакет `pong` для [hakios-xnu-kernel](https://github.com/xirthas/hakios-xnu-kernel) на ветке `common`. Проверен с коммитом `9c00d365` и деревом Android с A065. Первый профиль рассчитан на одно ядро CPU и готовый кадровый буфер UEFI. Все аппаратные функции в `features` выключены.

**На A065 проверена временная загрузка Mu-Silicium и `loader.efi` по USB.** [Результаты первого запуска](uefi/README.md#результаты-на-a065) подтверждают шаг 5. XNU пока запускали только в QEMU. С тестовым дисплеем OpenDuet и `loader.efi` в QEMU доходят до `platform pong` без ядра. С виртуальным оборудованием `qemu-virt` тот же загрузчик запускает XNU с профилем `phone_first` до тестовой оболочки. Оба запуска используют XNUP по адресу `0xb0000000`.

- [Mu-Silicium и временная загрузка `build/pong-usb.img`](uefi/README.md)
- [Подключение пакета и проверки](BUILDING.md)
- [Аппаратура, источники и разбор предыдущего порта](pong/README.md)
- [Плата](pong/board.dts) и [SoC](pong/soc.dtsi)

## Как пакет подключается к ядру

Пакет лежит в подкаталоге `pong/`. Это позволяет работать через `HAKIOS_DEVICES` прямо из этого репозитория и использовать штатный импорт `tools/device.py add --from`. У корневой раскладки с одним `board.dts` из раздела 8 `Documentation/porting.md` работает импорт, а поиск через переменную окружения ожидает `DIR/NAME/board.dts`.

1. `tools/boards.py` читает описание платы и SoC. Сборка генерирует `board_table.h` для XNU, `platforms.h` для загрузчика и `user_boards.h` для библиотек Darwin.
2. Загрузчик выбирает плату по физическому адресу кадрового буфера UEFI GOP. Имя из таблицы попадает в `/chosen/darwin-board`.
3. `drivers/board/board.c` находит строку платы. Запуск драйверов зависит от конфигурации сборки, описания платы и параметров загрузки. У ряда драйверов достаточно наличия секции, поэтому `rtc`, `backlight`, `thermal` и `storage` в первом профиле платы отсутствуют.
4. Аппаратные адреса, настройки и выбор функций остаются в пакете. Поддержка нового типа подключения требует общего поля схемы и реализации в драйвере с тестом на другом расположении выводов. Это граница между данными платы и кодом в `Documentation/architecture.md` и разделе 6 `Documentation/porting.md`.

Манифест `device/<vendor>/<codename>/product.json` относится к отдельному процессу сборки через `lunch` и `tools/package.py`. Переменная `HAKIOS_DEVICES` сама по себе продукт там не регистрирует.

## Состояние по Documentation/porting-checklist.md

| Шаг | Что подтверждено | Что осталось |
| --- | --- | --- |
| 1. Дерево Android | Снято с устройства с наложенными DTBO, определена активная панель, есть исходники Nothing | Повторять сверку при смене прошивки |
| 2. Пакет | Плата, SoC, описание и отдельный репозиторий | — |
| 3. Значения | `check`, первый шаг `doctor`, генерация таблиц, сверка с DTB | Окно I/O выбрано по адресам блоков. Нужна проверка на устройстве |
| 4. UEFI | Собраны три файла Mu-Silicium и USB-образ Android v4. `doctor pong` и тесты BootShim прошли | — |
| 5. Загрузчик | На A065 через `fastboot boot` подтверждены GOP, `board: pong`, USB и резерв XNUP | — |
| 6. XNU в QEMU | `make kernel-check` собрал arm64. Тестовая оболочка работает, в 34 тестах POST прошли 1345 проверок | Полный `make qemu` по критерию «ни одного FAIL» ещё не пройден |
| 7. Первый запуск | Собран и проверен тестовый XNUP с профилем `phone_first` | Проверить загрузку XNU на телефоне, затем `MiniIOMobileFramebuffer`, launchd и SpringBoard. Только после этого пробовать все восемь ядер и включать устройства по одному |

Порядок работ и ограничения описаны в [porting.md](https://github.com/xirthas/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/Documentation/porting.md) и [porting-checklist.md](https://github.com/xirthas/hakios-xnu-kernel/blob/af2c28996adea7dabcc63fe323a8170e1e8b9dd3/Documentation/porting-checklist.md).
