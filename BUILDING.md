# Проверка пакета Pong

Команды выполняются из каталога, где рядом лежат `hakios-pong` и `hakios-xnu-kernel`. Для проверки схемы нужен Python 3.12 или новее. Для теста загрузчика также нужны `clang`, `lld-link`, `ld.lld`, `llvm-objcopy` и `qemu-system-aarch64`.

Для сборки образа телефона есть [инструкция по Mu-Silicium](uefi/README.md).

## Внешний пакет

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
python3 hakios-pong/check.py
make -C hakios-xnu-kernel boards
hakios-xnu-kernel/tools/boards.py doctor pong
hakios-xnu-kernel/tools/boards.py status pong
```

Переменная задаётся абсолютным путём, потому что скрипты меняют рабочий каталог. Таблицы создаются в `hakios-xnu-kernel/build/boards/`. При отсутствии прошивки `doctor` укажет на три недостающих файла Mu-Silicium. Доступность функции в `status` означает, что хватает полей для генерации кода. Совместимость с электроникой проверяется отдельно.

Вместо переменной можно импортировать пакет в другую рабочую копию ядра.

```sh
hakios-xnu-kernel/tools/device.py add pong --from ./hakios-pong
hakios-xnu-kernel/tools/device.py list
# После редактирования исходного пакета
hakios-xnu-kernel/tools/device.py update pong
```

Импорт создаёт локальную копию в `arch/arm64/boot/dts/pong/` и метку `.from`. Она имеет приоритет над `HAKIOS_DEVICES`. Если обнаружена такая копия, `check.py` останавливается, чтобы не проверить устаревшие файлы. Сам импорт можно проверять через `tools/boards.py check`. Оба способа работают на чистом `common` с коммита `af2c2899`.

## Сверка с Android

Следующие две команды нужны только для нового снимка с одного подключённого телефона. Дерево и параметры загрузки могут содержать идентификаторы устройства. Хранить их следует за пределами репозиториев.

```sh
(umask 077 && mkdir -p local && adb exec-out su -c 'cat /sys/firmware/fdt' > local/pong.dtb)
(umask 077 && dtc -q -I dtb -O dts -o local/pong.dts local/pong.dtb)
```

Для уже снятого дерева достаточно выполнить проверки.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
python3 hakios-pong/check.py --dtb local/pong.dtb --android-kernel ../kernel/kernel_sm8475
hakios-xnu-kernel/tools/boards.py compare pong --dts local/pong.dts \
    --panel qcom,mdss_dsi_nt37705_visionox_amoled_120hz_cmd
```

На проверенном A065 с исправленным разбором Qualcomm DTS результат `compare` — 39 совпадений, 0 расхождений и 21 поле, которое команда не извлекла. На чистом `af2c2899` возможны ложные расхождения по EPSS и TLMM. `check.py` читает бинарное дерево отдельно, в том числе проверяет карту RAM, активную панель, GICR, SPMI и ссылки на регуляторы Goodix. Аргумент `--android-kernel` дополнительно сверяет регистры дисплея и тактирование SPI с исходниками Nothing через `tools/qupclocks.py`. Оба аргумента можно использовать независимо. Основания для остальных значений приведены в [описании платы](pong/README.md).

## Загрузчик в QEMU

```sh
python3 hakios-pong/check.py --qemu
# Либо тот же тест вместе с проверкой частного снимка Android
python3 hakios-pong/check.py --dtb local/pong.dtb --qemu
```

Сценарий собирает OpenDuet и `loader.efi` с тестовой идентификацией, упаковывает XNUP только с загрузчиком и проверяет заголовок Android v4. QEMU получает распакованную часть arm64. Эта проверка не моделирует ABL, UEFI телефона, дисплейный контроллер или USB. Дамп DTB используется только для сверки на хосте. Сценарий не вызывает ADB и fastboot.

Ожидаемые строки в `hakios-pong/build/qemu.log` идут в таком порядке.

```text
display 1080 x 2412 at b8000000
platform pong
payload entry 'loader.efi' size …
no kernel in payload
```

Последняя строка завершает тест. Статическая надпись POCO X5 Pro в шапке консоли из `arch/arm64/boot/src/console.c` не участвует в выборе платы.

## XNU в QEMU

Это отдельный тест пункта 6 из `Documentation/porting-checklist.md`. Для Linux нужны зависимости и SDK из `Documentation/building.md`, а также прошивка EDK II для QEMU AArch64. Здесь предполагается, что заголовки iPhoneOS 16.5 лежат в `local/sdks/`.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export DARWIN_SDK="$(realpath local/sdks/iPhoneOS16.5.sdk)"
make -C hakios-xnu-kernel kernel-check
python3 hakios-pong/check.py --xnu xnu-12377-hakios/BUILD/obj/mach.development.bcm2837
make -C hakios-xnu-kernel qemu
```

`--xnu` сначала выполняет проверку загрузчика, затем запускает XNU с тем же `loader.efi`, адресом XNUP `0xb0000000` и параметрами профиля `phone_first` для Pong. Второй запуск использует EDK II, виртуальное оборудование `qemu-virt`, один CPU и временный тестовый APFS-диск из `tools/qemu-root.sh`. В нём `/sbin/launchd` — тестовая программа HakiOS. В `hakios-pong/build/qemu-xnu.log` должны быть `hw.activecpu: 1`, `hw.board.name: qemu-virt` и `kern.ostype: Darwin`.

Полный `make qemu` — отдельная проверка проекта. При сбое первого сценария Make пропустит остальные. Их можно запустить независимо.

```sh
XNU=xnu-12377-hakios/BUILD/obj/mach.development.bcm2837
hakios-xnu-kernel/workbench/qemu_post_test.sh "$XNU"
hakios-xnu-kernel/workbench/qemu_smp_test.sh "$XNU"
```

Для контрольной сборки использованы clang и lld 23.1.7, `iPhoneOS16.5.sdk` из `theos/sdks` на `4e758fde` и XNU `12377.121.6`. Это сборка LLVM для проверки на хосте. Перед загрузкой на физическом устройстве требуется отдельно проверить компоновку и выбранный путь UEFI.

## Результаты контрольной сборки

| Проверка | Результат |
| --- | --- |
| Импорт и генерация | Сравнение всех трёх таблиц побайтно прошло между внешней сборкой, импортом в чистую копию `af2c2899` и сборкой XNU. |
| Тесты инструментов | 101 для плат, 23 для пакетов, 10 для mkboot, 31 для образов. Все 165 прошли. |
| `make check` и `make test` | В чистом и рабочем деревьях одинаковые ошибки ссылок на отсутствующие файлы `components/metal`, рассинхронизация справки boot-args, 8 неудачных Python-тестов и ошибки компиляции хостовых тестов Adreno и UFS. |
| XNU и XNUP | `make kernel-check` и `tools/image.py verify` для временного пакета `phone_first` прошли. В тесте `check.py --xnu` оболочка подтвердила одно активное ядро и плату `qemu-virt`. |
| Встроенные проверки XNU | `qemu_post_test.sh` выполнил 34 теста, прошли все 1345 проверок. |
| Многопроцессорный режим | В `qemu_smp_test.sh` прошли 8 из 10 проверок, включая четыре активных CPU, параллельные потоки и блокировки. Два условия ищут прежние строки `all started` для 1 и 4 CPU. Сейчас `drivers/iokit/GenericARMPE.cpp` отправляет другую строку через `loader_log_line`. |
| Полный `make qemu` | Первый сценарий прошёл 107 из 110 проверок. Не прошли поиск прежнего сообщения про второй CPU, проверка звукового файла и расширенных атрибутов. Повторный запуск в отдельной виртуальной машине подтвердил `hw.activecpu: 2`, значение атрибута `green` и `ENOATTR` после повторного удаления. |

В повторном тесте виртуального звука после выхода QEMU длины RIFF и data в WAV остались нулевыми, поэтому `tone_in_wav.py` отклонил файл. В 176400 байтах PCM за заголовком измерено 439,54 Гц в течение 1 с при заданных 440 Гц. Это результат для виртуального устройства. Физический аудиотракт Pong ещё не проверялся.

## Тестовый RAM-диск

[ramdisk.py](ramdisk.py) запускает штатный `tools/qemu-root.sh` из соседнего
`hakios-xnu-kernel`. Без аргументов получается исходный тестовый диск с оболочкой.
С параметрами `--fw` скрипт добавляет в `/fw` только перечисленные файлы из локального
`hakios-xnu-kernel/firmware/pong/fw/`, сохраняя относительные пути. Каждый файл нужно
указать отдельно. Ссылки, выход из каталога и файл `network` запрещены.

Из общего каталога репозиториев для теста без файлов телефона выполните

```sh
python3 hakios-pong/test_ramdisk.py
python3 hakios-pong/ramdisk.py
```

Параметр `--cpu-test` собирает отдельный диск `build/cpu-test.img` и сохраняет
обычный `test-root.img`. На Pong с восемью ядрами после 5 с простоя он запускает
восемь вычислительных потоков без привязки к CPU максимум на 30 с, затем открывает
оболочку. При отсутствии показаний `hw.thermal.hottest` или значении от 60 °C
тест пропускает или прекращает нагрузку. Потоки опрашивают последнее показание
TSENS каждые 250 мс. Свежесть показания зависит от периода опроса в ядре.
Эта проверка есть только в тестовой программе.

Для проверки добавления файла можно использовать локальную копию
`/vendor/firmware/haptic_ram.bin` с собственного A065. Сохраните её под тем же именем в
`firmware/pong/fw/` ядра. Сборщик не читает телефон. Пример сборки с этим файлом

```sh
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --fw haptic_ram.bin
python3 hakios-xnu-kernel/tools/apfs/apfs.py tree hakios-pong/build/test-root.img
```

Скрипт сверяет содержимое файлов в APFS и права запуска `/sbin/launchd` перед заменой
`build/test-root.img`. Готовый диск доступен только владельцу. Не публикуйте его.
Весь XNUP для `bench run` должен поместиться в 63 МиБ. Если задан `BENCH_KERNEL`,
сборщик учитывает размер ядра. Оставляйте место под заголовки, аргументы и идентификацию.

## XNU на телефоне

На A065 с B4.1-261014-1615 проверен запуск XNU 12377.121.6 из [резидентного USB-загрузчика](uefi/README.md#первый-запуск-на-a065). Для повторения нужен свежий сеанс `xnuloader` без предыдущих запусков ядра и без ранее отправленного системного диска. Подключите только Pong. Сначала проверьте `fastboot -s xnuloader getvar board`. Ожидается `pong`. Команды выполняются из родительского каталога репозиториев.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py  # либо добавьте --fw, как описано выше
export BENCH_RAMDISK="$(realpath hakios-pong/build/test-root.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_CMDLINE=rd=md0 \
    BENCH_SECS=60 BENCH_FOLLOW=2 BENCH_FOLLOW_KEEP=1 hakios-xnu-kernel/bench run
```

Команда `bench run` отправляет тестовый APFS-диск в одном XNUP с ядром. Если в загрузчике остался системный образ, перед запуском выполните `BENCH_BOARD=pong hakios-xnu-kernel/bench ramdisk none`. Иначе этот образ займёт `md0`, а тестовый диск станет `md1`. Профиль и пакет платы задают `cpus=1 ufs_native=0 ufs_write=0`. Проверьте `hakios-xnu-kernel/logs/last.log`.

На A065 проверен диск 4 МиБ с `/fw/haptic_ram.bin`. В двух запусках с `BENCH_SECS=45` были
`BSD root: md0`, `processors 1`, PID 1 и приглашение оболочки. Оба раза ядро вернулось в
загрузчик без паники. В логе остались сообщения об ошибке создания swap и три исключения
до запуска оболочки. В профиле `phone_first` стоит `haptic=0`, работу мотора эти тесты не проверяют.

В первом запуске планировщик зарегистрировал один процессор, а ядро определило плату `pong (Nothing Phone (2), sm8475)` с пустым списком функций. `MiniIOMobileFramebuffer` показал логический дисплей 1125 × 2436 на физической панели 1080 × 2412 с шагом строки 4320 байт. Логический размер задаёт тестовая идентификация. В UEFI до запуска XNU текстовая консоль 80 × 25 центрируется отдельно драйвером GraphicsConsoleDxe.

Ядро смонтировало `md0`, выполнило тестовый `/sbin/launchd` с PID 1 и вывело приглашение оболочки. По истечении 60 секунд загрузчик сообщил `result: returned 18452 0`. Паники не было. Ранний поиск `interrupt-controller` и `cpu-debug-interface` сообщил об отсутствии узлов, затем инициализировался GICv3 с таймером PPI 27. Создание swap-файла не удалось. В логе есть три сообщения `hakios: user exception` перед приглашением оболочки. Обработчик в `osfmk/arm64/sleh.c` выводит их до завершения обработки исключений. Эти сообщения не помешали запуску PID 1.

## Граница проверки

Перед запуском XNU на настоящем телефоне стоит учесть [задачи по UEFI и памяти](pong/README.md#перед-первым-запуском). Для временной загрузки подготовлен только `build/pong-usb.img` без ядра XNU. Не публикуйте DTB, файлы прошивки, IPSW и сгенерированную идентификацию устройства.

## Кнопки, часы и температура

Соберите ядро с исправлением SPMI v7 (`f3c5c388`) и текущим пакетом Pong. Проверьте
`check.py --dtb` с деревом A065. Начните со свежего сеанса `xnuloader` на Pong
без резидентного образа и с тестовым диском из раздела выше. Из общего каталога репозиториев выполните

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
export BENCH_RAMDISK="$(realpath hakios-pong/build/test-root.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=120 \
    BENCH_CMDLINE="rd=md0 cpus=1 buttons=1 rtc=1 thermal=1" hakios-xnu-kernel/bench run
grep -E 'buttons:|rtc:|thermal:' hakios-xnu-kernel/logs/last.log
```

После появления оболочки кратко нажмите и отпустите каждую кнопку по отдельности.
Смотрите события `PRESSED` и `released` с разными отметками времени. Некоторые строки в
логе повторяются в выводе ядра и загрузчика. В тесте на A065 за 120 секунд получены
две пары событий для каждой кнопки. Ядро вернулось в загрузчик без паники.

| Узел | Результат на A065 |
| --- | --- |
| SPMI v7 | Шина 0, 768 каналов. В сводке на 7506 чтений кнопок ноль ошибок. |
| Питание и громкость вниз | PMK8350 PON, канал 407, подтип 9, биты 7 и 6. |
| Громкость вверх | PM8350 GPIO6, канал 434, вход с подтяжкой вверх, нажатие даёт низкий уровень. |
| RTC | PMK8350, канал 51, `0x6100`. Счётчик вырос с 173660 с в Android до 173703 с в XNU за 44 с по часам хоста. Это счётчик, а не время Unix. |
| TSENS | Максимум за отдельные опросы 41,6–42,4 °C. В Android перед запуском датчики CPU показывали 37,0–40,2 °C. |

Тест проверяет только чтение температуры. Нижние границы групп взяты из Android
`policy0/4/7/cpuinfo_min_freq` с отбрасыванием долей МГц. При одном активном ядре
EPSS не управлял частотой групп 1 и 2. Ограничение частоты через `thermal=2` не проверено.

В отдельной экспериментальной сборке `battery=1` обнаружил оба протокола UEFI.
Они сообщили `present=0`, `SOC=0%` и `V=-1 mV`. В Android до и после проверки было 91 %.
Поэтому в рабочем пакете отсутствуют `uefi-charger` и `battery-uefi`.

## Goodix Berlin D

Начиная с ядра `b908d24e`, в свежем сеансе `xnuloader` с тестовым RAM-диском
можно проверить сенсор отдельно от кнопок. Из общего каталога репозиториев выполните

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
export BENCH_RAMDISK="$(realpath hakios-pong/build/test-root.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=180 \
    BENCH_CMDLINE="rd=md0 cpus=1 ufs_native=0 ufs_write=0 touchscreen=1 buttons=0" hakios-xnu-kernel/bench run
grep -E 'goodix: (chip|touch report|contacts|at the run|.*touch screen ready)' hakios-xnu-kernel/logs/last.log
```

После появления консоли коснитесь углов, проведите по диагонали и разведите два пальца.
Драйвер печатает первые 40 координат. Опрос продолжается до возврата в загрузчик.
В строке `contacts` сравните число нажатий и отпусканий и проверьте максимум
одновременных касаний `peak`. При подсчёте берите одну итоговую строку,
поскольку загрузчик может повторить записи консоли.

На A065 после временной загрузки UEFI у QUP0 SE4 отключён FIFO. Обмен идёт
через программный SPI с MISO на GPIO16 и MOSI на GPIO17. Параметр скорости
аппаратного SPI на этот режим не влияет. Контроллер вернул адрес отчётов
`0x10308` и размеры 1080 × 2412. В первом успешном тесте получено 1033 отчёта
без ошибок контрольных сумм, 15 нажатий, 680 перемещений и 15 отпусканий.

За 180 секунд повторного теста ядро приняло 2923 отчёта, включая 3710 позиций
пальцев. Счётчики показали `36 down, 2852 move, 36 up, peak 2` и `0 bad`.
После отключения AVDD общая с дисплеем линия IOVDD осталась включённой.
XNU вернулся в загрузчик без паники. Проверен ввод на уровне драйвера.
Обработка жестов в SpringBoard и точность у самой границы экрана требуют отдельного теста.

## Восемь ядер и DDR

На Nothing Phone (2) A065 проверены загрузка XNU с 2, 4 и 8 ядрами, управление
тремя группами частот EPSS и запрос пропускной способности памяти через RPMh.
Профиль `phone_first` по умолчанию по-прежнему запускает одно ядро.
Все тесты выполнялись через `fastboot boot` с тестовым APFS-диском в RAM.

### Что показал тест

На восьми ядрах среднее время четырёх раундов сократилось **на 26,9 %**
с 78,741 мс при `ddr=0` до 57,573 мс при `ddr=2`. Для каждого режима есть два коротких замера на одном
телефоне. В каждой паре менялся порядок режимов. Для сравнения использовано
время от старта первого потока до завершения последнего.

| Локальный лог | Режим | Время, мс | Запись, МиБ/с | Чтение, МиБ/с | Копирование, МиБ/с | Макс. TSENS, °C |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `201859-run.log` | `ddr=0` | 78,758 | 48 119 | 26 581 | 21 324 | 38,8 |
| `220015-run.log` | `ddr=2` | 57,638 | 74 201 | 36 374 | 30 590 | 38,0 |
| `220058-run.log` | `ddr=2` | 57,508 | 74 434 | 36 671 | 30 654 | 38,8 |
| `220136-run.log` | `ddr=0` | 78,724 | 48 793 | 26 512 | 21 145 | 38,0 |

В `membench=2` каждый поток выполняет четыре раунда записи, чтения и копирования
по 16 МиБ на операцию. Драйвер выводит сумму индивидуальных скоростей потоков
с меткой `MB/s`, хотя для расчёта использует 64 МиБ на операцию. Потоки переходят
между операциями в разное время, а часть обращений обслуживают кэши. Из этих
сумм нельзя вывести физическую пропускную способность шины или частоту DRAM.

В каждом зачтённом запуске XNU сообщил `all 8 processors are running (RRRRRRRR)`,
дошёл до оболочки и вернулся по таймеру без паники. Каждый лог содержит отдельную
строку `membench` для CPU0–CPU7. Предварительные тесты с повторяющимися номерами
CPU и с предупреждением планировщика об активном ожидании исключены. Начиная
с `b5b08040`, каждый поток закрепляется за своим CPU и ждёт общего сигнала старта.
В четырёх итоговых логах предупреждений планировщика не было.

### Настройки и воспроизведение

Сначала сверить DTB через `check.py --dtb`. В Android у групп CPU0–3, CPU4–6
и CPU7 отдельные окна EPSS. В ходе замеров XNU запросил верхние строки таблиц
13, 16 и 19, соответствующие 1804, 2496 и 2995 МГц в логе. Режим `cpu_gov=0`
удерживает эти запросы в течение короткого теста. `thermal=1` только читает
датчики. Эти замеры не проверяют длительную нагрузку и ограничение частоты
через `thermal=2`.

Из общего каталога репозиториев подготовить окружение и выбрать один режим.
Для каждого запуска нужен свежий сеанс `xnuloader` с `board: pong` и тестовым
RAM-диском из раздела выше. После возврата ядра перед следующим тестом заново
загрузить `pong-usb.img` через `fastboot boot`.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
export BENCH_RAMDISK="$(realpath hakios-pong/build/test-root.img)"
export BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first
common="rd=md0 ufs_native=0 ufs_write=0 thermal=1 park_small=0"
measure="cpus=8 cpufreq=1 cpu_gov=0 membench=2"

# Сначала прочитать базу команд и состояние RPMh без запроса полосы.
seconds=24 mode="cpus=4 cpufreq=0 ddr=1"
# Для каждого из двух замеров выбрать вместо строки выше одну из следующих.
# seconds=18 mode="$measure ddr=0"
# seconds=18 mode="$measure ddr=2 ddr_vote=16383 ddr_rest=9936"

hakios-xnu-kernel/bench ramdisk none
BENCH_SECS="$seconds" BENCH_CMDLINE="$common $mode" hakios-xnu-kernel/bench run
grep -E 'all 8 processors|ddr: (BCM (MC0|SH0|ACV)|memory bandwidth)|membench:|fail-safe|panic\(cpu' \
    hakios-xnu-kernel/logs/last.log
```

В режиме чтения (`161825-run.log`, 4 ядра, 24 с) обнаружены MC0 по адресу
`0x50000`, SH0 по `0x50004` и ACV по `0x50058`. Для ACV значение `0x8`
совпадает с маской AP в Android `drivers/interconnect/qcom/waipio.c`.
При `ddr=0` XNU оставляет настройки загрузчика без своего запроса.
При `ddr=2` оба запуска подтвердили запрос `16383` для MC0 и SH0, затем
`memory bandwidth vote 9936 for the loader: done`. Число 9936 выбрано по
пиковому полю команды MC0, оставленной прошивкой. Для SH0 там было 7570.
Параметр `ddr_rest` задаёт одно общее значение для обоих ресурсов, поэтому
исходные запросы восстанавливаются лишь приблизительно.
