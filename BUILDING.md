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

## Adreno 730v3

На A065 с ядром `5dd93456` проверены запуск GMU и командного процессора
Gen7.4.0 и запись в память XNU. С ядром `cd19236a` GPU также рисует три
полосы и переносит кадр в экранный буфер. С ядром `56a19c3c` проверены
вершинный и фрагментный шейдеры. С ядром `d4dd2f00` проверена выборка
из текстуры BGRA8. С ядром `f462f52b` проверены билинейная фильтрация
и наложение полупрозрачного слоя, с `5e559673` — анимация с двумя
буферами. Это однократные тесты при загрузке. С ядром `7555c1ff`
доступен [постоянный драйвер HakiosGPU](#постоянный-драйвер-hakiosgpu).
SpringBoard по-прежнему использует программный рендеринг. Прерывания,
восстановление после зависания и динамическая смена частоты GPU в эти
тесты не входят.

### Подготовка

В Android с root скопируйте только четыре файла своего телефона. Команды
выполняются из родительского каталога репозиториев. Для сверки нужен
[снимок DT](#сверка-с-android). Не добавляйте прошивки и журналы в Git.

```sh
(
  set -e
  umask 077
  fw=hakios-xnu-kernel/firmware/pong/fw
  mkdir -p "$fw"
  for f in gmu_gen70000.bin a730_sqe.fw a730_zap.mdt a730_zap.b01; do
    adb exec-out su -c "cat /vendor/firmware/$f" > "$fw/$f.tmp"
    test -s "$fw/$f.tmp"
    mv "$fw/$f.tmp" "$fw/$f"
  done
)
export HAKIOS_DEVICES="$PWD/hakios-pong"
export DARWIN_SDK="$PWD/local/sdks/iPhoneOS16.5.sdk"
python3 hakios-pong/check.py --dtb local/pong.dtb
make -C hakios-xnu-kernel kernel-check
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
python3 hakios-pong/ramdisk.py --gpu-test
export BENCH_RAMDISK="$PWD/hakios-pong/build/gen7.img"
```

Получается APFS размером 4 МиБ с тестовой оболочкой, двумя текстурами
`/gpu/texture.bgra` и `/gpu/overlay.bgra` и четырьмя файлами в `/fw`.
На проверенном устройстве их размеры в порядке команд выше составили
57 272, 75 924, 4 044 и 2 236 байт.

### Запуск из RAM

Начните с нового сеанса загрузчика. Если телефон уже в штатном
bootloader, пропустите `adb reboot bootloader`. Нужен собранный
[USB-образ](uefi/README.md). После `fastboot boot` дождитесь ответа
`board: pong`. Системный диск Darwin для этой проверки не нужен.

```sh
adb reboot bootloader
fastboot boot hakios-pong/build/pong-usb.img
fastboot -s xnuloader getvar board
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_HOME=fastboot \
  BENCH_SECS=52 BENCH_FOLLOW=1 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 adreno7=11" hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
```

`bootcpu=1` оставляет CPU0 загрузчику для чтения журнала. После штатного
возврата из XNU последняя пара запросов должна дать `taro` и `no`.
Для каждого следующего теста заново выполните `fastboot boot`.
Диагностика отключена во всех обычных профилях. `gpu=0 metal=0`
оставляет выключенными постоянный драйвер и графический стек.

| Параметр | Последняя проверка |
| --- | --- |
| `adreno7=1` | Питание CX, тактирование, исходное состояние GMU и SMMU |
| `adreno7=2` | Загрузка GMU, выход из сброса и запуск HFI |
| `adreno7=3` | Ответы HFI, запрос 220 МГц и включение GX |
| `adreno7=4` | SQE, CP_ME_INIT, ZAP через PAS 13 и две записи CP_MEM_WRITE |
| `adreno7=5` | Три заливки CP_BLIT в отдельном буфере, проверка всех пикселей и границ |
| `adreno7=6` | Копирование проверенного кадра командой CP_MEMCPY в экранный буфер и сверка результата |
| `adreno7=7` | Отрисовка цветного треугольника, проверка геометрии, интерполяции и вывода на экран |
| `adreno7=8` | Два треугольника с общей текстурой, проверка выборки и вывода прямоугольника |
| `adreno7=9` | Тот же пейзаж с билинейной фильтрацией |
| `adreno7=10` | Билинейная фильтрация двух текстур и аппаратное альфа-смешивание |
| `adreno7=11` | Анимация с двумя буферами рендеринга и выводом по счётчикам развёртки |

### Постоянный драйвер HakiosGPU

При `gpu=1` ядро проверяет наличие четырёх файлов в `/fw`, запускает
GMU, GX и SQE, проверяет ZAP и две записи в память. После успешной
проверки оно сохраняет питание GX, таблицы SMMU и очередь команд до
остановки XNU. Программы получают доступ к GPU через службу IOKit
`HakiosGPU`. Если задан `adreno7=1..11`, выполняется только выбранная
диагностика. В профилях `phone_first` и `pong_darwin` осталось `gpu=0`.

Для проверки нужны файлы и переменные из [подготовки](#подготовка),
тестовый клиент из коммита `a2edf6b` и телефон в штатном bootloader.
Отдельный образ занимает 4 МиБ. Результат заливки читается из памяти,
на панели остаётся консоль.

```sh
python3 hakios-pong/ramdisk.py --gpu-client-test
export BENCH_RAMDISK="$PWD/hakios-pong/build/gpu-client-test.img"
fastboot boot hakios-pong/build/pong-usb.img
fastboot -s xnuloader getvar board
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_HOME=fastboot \
  BENCH_SECS=40 BENCH_FOLLOW=1 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="rd=md0 cpus=7 bootcpu=1 gpu=1" hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
```

[Клиент](gpu-client-test.c) проверяет идентификатор `0x07030002` и
отправляет три серии по 256 заданий с паузами по три секунды. В каждом
задании есть запись `CP_MEM_WRITE`, в последнем задании серии второй
командный буфер задаёт заливку `CP_BLIT` размером 32 × 32. Проверяются
номера завершения (fence), все записанные слова, 1024 пикселя каждой
заливки и контрольные значения по краям. Между сериями клиент закрывает
оба GPU-буфера и отображает новые страницы по тем же адресам GPU.
Содержимое старых страниц проверяется повторно. Так тест охватывает
несколько оборотов кольцевой очереди и сброс TLB для ASID 2.

На A065 с `phone_first` получены следующие результаты. Имена журналов
указаны относительно локального каталога `hakios-xnu-kernel/logs`.

| Журнал | Параметры сверх `rd=md0 bootcpu=1 gpu=1` | Результат |
| --- | --- | --- |
| `124112-run.log` | `cpus=7`, 40 с | 768/768, три заливки, в счётчиках GPU 3046 мкс |
| `124209-run.log` | `cpus=1 gpu_spare=0 gpu_fair_ms=0`, 20 с | 768/768, три заливки, в счётчиках GPU 3081 мкс |
| `124029-run.log` | `cpus=1 adreno7=10`, диск `gen7.img` | Тест смешивания прошёл, служба не запускалась |

В двух запусках клиента выходной адрес был `0x20010000`. Критерии
успеха в журнале — обе строки ниже. При выходе драйвер дождался
завершения очереди, сбросил GMU и отключил все шесть потоков SMMU.

```text
gpu-test: PASS
adreno7: shutdown PASS fence 768/768 idle 1 global fault 0 reset 1 detached 6
```

Статистика времени учитывает исполнение команд на GPU. Периодический
отчёт IOKit тоже читает и обнуляет эти счётчики. В раннем запуске
`123442-run.log` отчёт забрал первые 512 заданий, и клиент ошибочно
вывел `FAIL` при завершённых 768 записях. Теперь клиент читает статистику
после каждой серии и определяет успех по fence и содержимому памяти.

При подготовке очереди сверены [Vermeer](https://github.com/akusind672-del/hakios-vermeer/blob/ee3ededf66461cf3d9e588b6598bc189a8b74b6f/drivers/board/adreno_vermeer.c#L3849-L3922)
и [драйвер A750 для Shennong](https://github.com/nokichh/hakios-xnu-kernel/blob/f17cb23c814aee4bf3a37cb9765f9acc9d7e6017/drivers/board/adreno_a750.c#L4025-L4105).
Для A730v3 выбран прямой рендеринг в системную память через поток BR
без параллельного биннинга. Перед публикацией fence драйвер синхронизирует
поток и ждёт окончания записей. Сброс кэша цвета задаёт сам клиент.

Доступ рассчитан на доверенные программы с общим адресным пространством
GPU. Частота запрашивается на уровне 220 МГц. Завершение проверяется
опросом памяти. Автоматического восстановления после зависания и
управления частотой под нагрузкой пока нет. Этот тест работает с буферами
процесса. Для проверки [Mesa Freedreno и IOSurface](mesa/README.md)
используйте отдельный образ с Darwin и ядро начиная с `19fd7b5c`.
[Тест Metal через Arcturus](metal/README.md) проверяет обнаружение устройства,
загрузку шейдеров и очереди команд. Для [композиции интерфейса через Metal
в backboardd](metal/CoreAnimation.md) используйте отдельный малый диск
`coreanimation.apfs`. В этом режиме приложения рисуют собственные слои
программно, оконный сервер собирает их на GPU.

### Анимация с двойной буферизацией

Для `adreno7=11` подходит тот же образ `gen7.img` с двумя текстурами,
что и для режима 10. Шар и облака проходят по дуге вправо и обратно
за 120 кадров. Пейзаж остаётся на месте. По умолчанию тест останавливается
справа после 420 кадров. Параметр `adreno7_frames=N` позволяет остановить
тест на кадре от 1 до 420. Например, для проверки верхней точки дуги
замените строку с аргументами в команде запуска из RAM на следующую.

```sh
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 adreno7=11 adreno7_frames=31" hakios-xnu-kernel/bench run
```

После остановки движения, пока XNU ещё работает, выполните во втором
терминале следующие команды. Для проверки PNG нужен Pillow.

```sh
BENCH_BOARD=pong hakios-xnu-kernel/bench screenshot /tmp/pong-animation.png
python3 hakios-pong/gpu_texture.py --mode animation /tmp/pong-animation.png
```

GPU поочерёдно рисует фон и движущийся слой в двух буферах 768 × 768.
Каждый кадр получает собственную метку завершения записи. Когда контроллер
дисплея прочитал строки картинки, GPU копирует прямоугольник 672 × 448
в экранный буфер через `CP_MEMCPY`. После завершения копирования буферы
меняются ролями. Адрес экранного буфера остаётся прежним. Аппаратное
переключение адресов в DPU здесь не используется. Тест сам включает
чтение счётчиков `display-scan` в командном режиме и работает с `fb_scan=0`.

На каждом кадре драйвер сверяет контрольные области памяти, выборку
пикселей с расчётом на CPU и выборку экранного буфера с результатом GPU.
Начальный и последний кадры проверяются целиком. Счётчик `late` отмечает
случаи, когда к концу копирования развёртка уже вернулась к картинке.

На Pong с `phone_first` и одним ядром оба запуска завершились с
`test 11 PASS global fault 0 reset 1 detached 6`. Цель в 30 кадров/с
задана в тесте. Предельная производительность GPU не измерялась.

| Журнал | Кадры | Время анимации | Самое долгое копирование | Опоздания | Смещение слоя в конце |
|---|---:|---:|---:|---:|---|
| `000933-run.log` | 420 | 14,012 с | 2,595 мс | 0 | 240 вправо |
| `001025-run.log` | 31 | 1,041 с | 2,584 мс | 0 | 124 вправо, 40 вверх |

На панели в запуске `000711-run.log` подтверждено плавное движение
без заметных разрывов и следов. Затем высоту дуги уменьшили с 60 до
40 пикселей, чтобы верх шара оставался виден. Для новой траектории
проверены оба остановленных кадра и снимок в движении со смещением
100 вправо и 39 вверх. Во всех трёх PNG максимальная ошибка RGB
составила 2 из 255 при проверке 301 056 пикселей и чёрного фона.

Загрузчик передаёт по USB содержимое текущего экранного буфера. Два
других снимка в движении в `000933-run.log` содержали строки соседних
кадров и не прошли проверку. Для воспроизводимой сверки одного кадра
используйте остановку через `adreno7_frames`.

### Текстурированный прямоугольник

Для `adreno7=8` пересоберите старый образ командой
`python3 hakios-pong/ramdisk.py --gpu-test`. Сборщик создаёт пиксельный
пейзаж с солнцем справа, горами, водой и деревьями. На телефоне он виден
по центру чёрного экрана. Пока идёт тест, во втором терминале можно
снять и проверить кадр. Для проверки PNG нужен Pillow.

```sh
BENCH_BOARD=pong hakios-xnu-kernel/bench screenshot /tmp/pong-texture.png
python3 hakios-pong/gpu_texture.py /tmp/pong-texture.png
```

Файл содержит 96 × 64 пикселя BGRA8 сверху вниз без заголовка,
24 576 байт. Драйвер отклоняет отсутствующий, одноцветный или неверный
по размеру образец. При загрузке он копирует строки длиной 384 байта
в отдельный буфер с шагом 512 байт, доступный GPU только для чтения.
Код шейдеров, четыре вершины и дескрипторы текстуры и сэмплера задаёт
ядро. В файле хранятся только пиксели.

Команда `CP_DRAW_INDX_OFFSET` рисует полосу из двух треугольников.
Фрагментный шейдер интерполирует UV и выполняет `textureLod(tex, uv.xy, 0.0)`
с выборкой ближайшего текселя. Каждый тексель занимает квадрат 7 × 7.
Драйвер сравнивает результат с исходным файлом до вывода на экран.
Проверка PNG отдельно сверяет 301 056 пикселей прямоугольника 672 × 448
и весь чёрный фон с эталоном из `gpu_texture.py`.

На Pong с `phone_first` и `cpus=1 bootcpu=1` оба запуска прошли
(`234831-run.log` и `235053-run.log`). Снимки совпали побайтно. На панели
подтверждены ориентация пейзажа и отсутствие шва по диагонали.
В промежуточном запуске `adreno7=7` (`235009-run.log`) снимок треугольника
совпал с прежним. После проверок телефон вернулся в штатный bootloader.

```text
adreno7: texture 96x64 BGRA8 from md0, GPU pitch 512
adreno7: CP_DRAW_INDX_OFFSET drained 451
adreno7: verified 672x448 texture, nearest samples and guards
adreno7: texture verified 2604960 pixels and guards
adreno7: CP_MEMCPY verified 10419840 scanout bytes
adreno7: test 8 PASS global fault 0 reset 1 detached 6
```

### Билинейная фильтрация и альфа-смешивание

Для режима 10 пересоберите `gen7.img` командой
`python3 hakios-pong/ramdisk.py --gpu-test`. В старом образе нет второго
слоя. Запустите тест из RAM по инструкции выше. Пока на экране виден
пейзаж, во втором терминале снимите и проверьте кадр.

```sh
BENCH_BOARD=pong hakios-xnu-kernel/bench screenshot /tmp/pong-blend.png
python3 hakios-pong/gpu_texture.py --mode blend /tmp/pong-blend.png
```

Для режима 9 укажите `--mode linear`, для режима 8 — `--mode nearest`.
В режиме 9 GPU увеличивает пейзаж с 96 × 64 до 672 × 448 и смешивает
цвета четырёх соседних текселей. При семикратном увеличении контуры
становятся мягче. По краям сэмплер повторяет крайние тексели.

В режиме 10 GPU за второй проход рисует поверх пейзажа бирюзовый
воздушный шар слева и полупрозрачные облака. У обоих слоёв один уровень
детализации. Фон непрозрачный. В `overlay.bgra` каналы цвета заранее
умножены на альфу, чтобы при фильтрации края сохраняли цвет. Блок
смешивания GPU вычисляет `src + dst × (1 − src.a)` для цвета и альфы.
На снимке в точке (514, 199) от левого верхнего угла прямоугольника
облако с альфой 128 из 255 изменило RGB с (255, 192, 117) на (255, 211, 161).

На Pong с `phone_first`, `rd=md0 cpus=1 bootcpu=1` все три запуска
завершились с `PASS` и `global fault 0`. Драйвер проверил границы
буферов, альфу и 10 419 840 байт экранного буфера. В таблице приведено
число пикселей из 301 056 с отклонением хотя бы одного канала RGB
более чем на единицу.

| Режим | Журнал | Эталон ядра | Проверка PNG | Макс. отклонение RGB |
|---|---|---:|---:|---:|
| 8 | `235922-run.log` | 0 | 0 | 0 |
| 9 | `235539-run.log` | 1 | 1 | 2 |
| 10 | `235620-run.log` | 28 | 29 | 2 |

В первом запуске режима 9 (`235458-run.log`) один пиксель у звезды
вышел за исходный допуск 1. Для фильтрованных RGB внутри прямоугольника
допуск увеличен до 2 из 255 с учётом точности интерполяции. Ядро
округляет оба слоя до смешивания, а проверка PNG сохраняет дробные
значения верхнего слоя до конца расчёта. Альфа в буфере GPU, чёрные
поля и режим 8 проверяются точно. Снимок режима 8 побайтно совпал с
прежним. На панели подтверждена видимость шара и облаков поверх заката.

### Треугольник и шейдеры

При `adreno7=7` после проверки записи в память GPU рисует треугольник
на чёрном фоне. Красная вершина находится сверху, зелёная внизу слева,
синяя внизу справа. Пока тест идёт, снимок можно получить во втором
терминале из родительского каталога репозиториев.

```sh
BENCH_BOARD=pong hakios-xnu-kernel/bench screenshot /tmp/pong-triangle.png
```

В `drivers/board/adreno_gen7_draw.h` ядра находятся программы для обоих
тестов в машинном коде Adreno. Их получили из GLSL с помощью glslang и
Turnip 25.0.7 для ревизии `0x07030002`. На телефоне компилятор не нужен.
Для GPU страница с программами и тремя вершинами доступна только для чтения.
Вершинный шейдер умножает координаты X и Y на 7/8 и передаёт цвет.
Фрагментный шейдер интерполирует четыре компонента цвета по координатам
центра пикселя. Команда `CP_DRAW_INDX_OFFSET` рисует один треугольник
в отдельном буфере BGRA8 размером 768 × 768.

CPU проверяет форму и цвет каждого пикселя, включая чёрный фон, и по
4096 байт с обеих сторон буфера. Допуск для каждого канала RGB составляет
одну единицу из 255. GPU переносит строки в центр кадра с шагом строки
панели, затем копирует проверенный кадр в экранный буфер. На Pong шаг
равен 4320 байтам. CPU сверяет оба результата с проверенным изображением.

В первом запуске (`074341-run.log`) команда завершилась, но пиксели
остались нулевыми. Проверка остановила вывод. После явной инициализации
состояния 3D-конвейера и задания шага вершин через `CP_CONTEXT_REG_BUNCH`
три теста прошли (`074445-run.log`, `074625-run.log`, `234231-run.log`).
Конкретный регистр, вызвавший первый сбой, отдельно не определяли.
Все три снимка совпали побайтно. Независимая проверка PNG по координатам
вершин дала 225 792 закрашенных пикселя и точное совпадение всех каналов
RGB. Положение треугольника и цвета подтверждены на экране телефона.

В итоговом запуске с `phone_first`, `cpus=1 bootcpu=1` и тестовым
RAM-диском XNU вернул управление загрузчику без паники.

```text
adreno7: CP_DRAW_INDX_OFFSET drained 445
adreno7: triangle top 0xffed0909 left 0xff09e80e right 0xff090ee9 center 0xff7f4040
adreno7: verified triangle coverage, RGB interpolation and guards
adreno7: triangle verified 2604960 pixels and guards
adreno7: CP_MEMCPY verified 10419840 scanout bytes
adreno7: test 7 PASS global fault 0 reset 1 detached 6
```

### Заливка и вывод на экран

При `adreno7=6` цветные полосы занимают экран вместо текстовой консоли.
Журнал остаётся доступен через USB. Во время теста снимок можно получить
из второго терминала командой `BENCH_BOARD=pong hakios-xnu-kernel/bench screenshot`.
Для проверки заливки без вывода укажите `adreno7=5`.

Шаг строки панели равен 4320 байтам. Блок 2D принимает шаг в единицах
по 64 байта. Для одноцветных горизонтальных полос две строки можно
объединить в одну. Получается 1206 строк по 8640 байт без пропусков.
Размеры и адрес буфера берутся из сведений загрузчика. После заливки
GPU очищает кэши и записывает маркер завершения. CPU проверяет цвета
и по 64 байта до и после изображения. Только после этого драйвер
отображает экранный буфер в SMMU и отправляет команды копирования GPU.
Контроллер дисплея продолжает читать кадр по прежнему адресу. Синхронизация
с развёрткой и переключение буферов в этом тесте не проверяются.

На Pong с `phone_first`, `cpus=1 bootcpu=1` и тестовым RAM-диском
этап 5 прошёл отдельно (`071933-run.log`). После этого запуска команда
возврата привела в Android, откуда телефон вернули через `adb reboot bootloader`.
Этап 6 (`072158-run.log`) завершился без паники с возвратом в штатный
bootloader. Разделы не менялись.

```text
adreno7: panel 1080x2412 RB pitch 8640 rows 1206
adreno7: fence 0x7b117 samples 0xffe06020/0xff20b870/0xff2070e0
adreno7: CP_BLIT verified 2604960 pixels and guards
adreno7: CP_MEMCPY verified 10419840 scanout bytes
adreno7: test 6 PASS global fault 0 reset 1 detached 6
```

На телефоне визуально подтверждён порядок полос сверху вниз. На снимке
1080 × 2412 проверены все три области по 804 строки и 868 320 пикселей.

| Строки с нуля | Цвет | RGB |
| --- | --- | --- |
| 0–803 | Оранжевый | `#e06020` |
| 804–1607 | Зелёный | `#20b870` |
| 1608–2411 | Синий | `#2070e0` |

После добавления треугольника повторно проверили `adreno7=6` на ядре
`56a19c3c` (`234329-run.log`). Снимок полос побайтно совпал с исходным.
После теста проверили штатный bootloader по ответам `product: taro` и
`is-userspace: no`.

### Запуск GMU и запись в память

В `230812-run.log` без привязки LPAC очередь остановилась на 0 из 10 слов
`CP_ME_INIT`, хотя глобальный статус ошибок SMMU был нулевым.
В контексте 0 теперь работают обе пары потоков GPU `0/0x400` и LPAC
`1/0x401`. У GMU собственный контекст 1 с потоками `5/0x405`.
Защищённые потоки в тесте не используются. Для ZAP нужна отдельная
область `gpu_microcode_mem` размером 8 КиБ с адреса `0x8b91a000`.
Она входит в резерв PIL загрузчика. Проверка PAS обязательна.

Три запуска с одним ядром XNU прошли без паники. В локальных журналах
`230904-run.log`, `231129-run.log` и `071111-run.log` обе записи совпали.
Последний запуск использовал `--gpu-test`. Из него взяты строки ниже.

```text
adreno7: GMU PASS fw 0x100 hfi 0x1
adreno7: PAS13 ZAP authenticated
adreno7: CP_MEM_WRITE iova 0x10000004 before 0 expected 0x7ace5510 read 0x7ace5510 guards 0x11223344/0x55667788
adreno7: CP_MEM_WRITE iova 0x10000004 before 0x7ace5510 expected 0x8531aaef read 0x8531aaef guards 0x11223344/0x55667788
adreno7: test 4 PASS global fault 0 reset 1 detached 6
```

CPU читает результат через некэшируемое отображение и проверяет два
соседних слова. Адрес `0x10000004` существует в адресном пространстве GPU.
В двух последних запусках дополнительно проверены возврат GMU в сброс
и перевод шести потоков DMA в режим отказа. Тест оставляет страницы
закреплёнными до перезагрузки. Для общих линий MX и CX запрошены верхние
уровни из базы RPMh, чтобы не снижать ранее выставленные значения.
Полного отключения питания и восстановления голосов пока нет.
GMU подтвердил запрос 220 МГц, фактическая частота отдельно не измерялась.

Сверка проводилась с `kernel_sm8475` на `1f3234f72`
(`gpucc-waipio.c`, `adreno-gpulist.h`, `adreno_gen7*.c`, `gen7_reg.h`),
живым деревом Android и [UniXNU-pong, ревизия 93c2abb](https://github.com/Chengdong-Yu/UniXNU-pong/tree/93c2abb/drivers/PongAdreno).
В Android `qcom,tcs-config` начинается с типа 2, что по
`qcom,rpmh-rsc.h` означает активные слоты. Драйвер использует
существующий общий вызов RPMh для первого активного слота.

## Darwin 27.2 и SpringBoard

### Почему падал PID 1

В `134404-run.log` с образом 24B119 ядро смонтировало System на `md0`.
Имя `launchd[1]` относится к `/sbin/launchd` из `init/stage0.c`. Его
задача — смонтировать второй диск `md1` в `/hakios` и передать управление
`/hakios/sbin/init`. Уже тот запускает Apple `/sbin/launchd.darwin`.

В первом запуске до монтирования `md1` дело не дошло. `namespace 2 subcode 0x5`
означал SIGTRAP. После вычитания сдвига shared cache из PC
(`0x19f40e504 - 0x1ee84000 = 0x18058a504`) адрес в кэше 24B119 попадает
на `brk #1` в `_xzm_main_malloc_zone_create.cold.3`. Причина в сообщении
`BUG IN LIBMALLOC: couldn't find executable_boothash`. XNU формирует этот
параметр при наличии CDHash. У старого `stage0` отсутствовал `LC_CODE_SIGNATURE`,
а прежняя обёртка LLVM теряла `-static`. Вместо прямого входа в `_start` запускался
`dyld`, который доходил до инициализации malloc.

С коммита ядра `cc6a2346` обёртка `kernel/host/llvm/ld` использует
`place-kernel.py --program` для статических программ. Менять код XNU или
Apple `launchd` для этого не потребовалось.

### Идентификация для Apple launchd

В `123339-run.log` исправленный `stage0` смонтировал `md1`. Процесс
`/hakios/sbin/init` прошёл 35 проверок без ошибок и запустил Apple
`launchd.darwin`. При использовании USB-загрузчика с `--placeholder` без
идентификации в XNUP уже этот процесс завершился с `namespace 35 subcode 0x6`
и сообщением `failed to query hardware target: 22`. В журнале виден
`sysctl` с MIB `6 26` (`hw.target`), вернувший `EINVAL`. На ARM64
`IODTPlatformExpert::getTargetName` получает имя из первого элемента
`compatible` в корне дерева. В исходном запуске `134404-run.log` модель уже
была задана. Это отдельная проблема загрузчика с заглушкой.

Передавайте `BENCH_IDENTITY` из того же IPSW с каждым запуском. Для
`iPhone12,1` это `Firmware/all_flash/DeviceTree.n104ap.im4p` или уже
распакованный `DeviceTree.bin` (N104AP, t8030, 828 × 1792, масштаб 2).
Публиковать эти данные вместе с платой или загрузчиком не нужно.

### Повторная сборка и запуск

Для ранее подготовленного [окружения Darwin 27.2](https://github.com/xirthas/hakios-xnu-kernel/blob/383e4dc8/darwin/README.md#fitting-the-system-image-in-one-fastboot-download)
с LLVM, библиотеками и кэшем 24B119 пересоберите **оба** диска. Обновление
одного ядра оставит старый `stage0` в System. Для сборки в каталоге
`hakios-xnu-kernel` используйте отдельное рабочее дерево для System.
Скрипт сборки малого диска перезаписывает `root26-darwin.apfs`,
`root26-darwin-tree` и `jobs26` в `$IOS`. Если нужны исходные артефакты,
работайте с копией каталога `ios27`.

```sh
export IOS="$(realpath ../ios27)" OBJ="$(realpath ../ios27/obj)"
BOARD='' SHARE=1 bash darwin/userland/root26-darwin.sh
cp "$IOS/root26-darwin.apfs" "$IOS/root26-static.apfs"
PRUNE_4G=1 LAUNCHDAEMONS="$IOS/jobs26" WORK="$IOS/image-tree-static" \
  python3 darwin/tools/mkimage26.py --prune "$IOS/system27-static.apfs"
```

До передачи по USB проверьте содержимое готовых APFS и подготовьте
идентификацию для XNUP. Первый вызов читает исходный DeviceTree из IPSW.
Второй записывает локальный файл IDNT для `bench`.

```sh
python3 ../hakios-pong/check.py --darwin "$IOS/system27-static.apfs" \
  "$IOS/root26-static.apfs" "$IOS/DeviceTree.bin"
python3 arch/arm64/boot/mkidentity.py --blob "$IOS/identity.bin" "$IOS/DeviceTree.bin"
```

Проверка ищет у `stage0` и `init` вход `LC_UNIXTHREAD` без
`LC_LOAD_DYLINKER` и `LC_MAIN`, проверяет наличие Apple `launchd.darwin`
и кэша заданий, выводит модель и `hw.target` для сверки с IPSW.
У Apple `launchd.darwin` вход через dyld штатный.
При отладке использованы отдельные копии исходных деревьев с заменой
только пяти программ libmini. Размер System остался 4 284 829 696 байт.

После свежего `fastboot boot` и проверки `board: pong` на `xnuloader`
выполните из того же каталога

```sh
export HAKIOS_DEVICES="$(realpath ../hakios-pong)" BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first
export BENCH_KERNEL="$(realpath ../xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
export BENCH_RAMDISK="$IOS/root26-static.apfs" BENCH_HOME=fastboot
export BENCH_IDENTITY="$IOS/identity.bin"
./bench ramdisk "$IOS/system27-static.apfs"
BENCH_SECS=300 BENCH_FOLLOW=6 \
  BENCH_CMDLINE="cpus=1 bootcpu=1 systrace=0 launchd_unsecure_cache=1 ufs_native=0 ufs_write=0" ./bench run
fastboot -s xnuloader reboot bootloader
```

Для восьми ядер сохраните те же переменные окружения и замените команду
`./bench run` вместе с её параметрами на следующую. Для каждого нового
запуска XNU заново загрузите USB-образ через `fastboot boot` и передайте
System через `./bench ramdisk`.

```sh
BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_8_defconfig" \
  BENCH_SECS=300 BENCH_FOLLOW='' \
  BENCH_CMDLINE="systrace=0 cpu_gov=0 thermal=2 th_trip=480 th_clear=440 th_critical=600 th_period_ms=250 cpuload=3000 launchd_unsecure_cache=1 ufs_native=0 ufs_write=0" ./bench run
```

Этот вариант включает Goodix и кнопки. Управление частотами передано
термоограничителю с порогами 48 и 44 °C. В обоих вариантах GPU выключен.
При `cpus=1 bootcpu=1` загрузчик остаётся на отдельном ядре. Во втором
терминале с тем же окружением можно получить кадр командой
`./bench screenshot /tmp/pong.png` или завершить тест через `./bench stop`.
При `cpus=8` без `bootcpu` загрузчик передаёт XNU и своё ядро.
USB-команды в это время недоступны. Выставьте конечный `BENCH_SECS`
и дождитесь `result: returned` и выгрузки журнала перед возвратом
в штатный bootloader. В тесте `BENCH_FOLLOW=6` не дал промежуточных
снимков журнала, поэтому в примере периодический опрос отключён.

Для отладки SpringBoard с семью ядрами оставьте CPU0 загрузчику.
Вместо команды запуска для восьми ядер используйте

```sh
BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_8_defconfig" \
  BENCH_SECS=200 BENCH_FOLLOW=6 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="cpus=7 bootcpu=1 systrace=0 ustacks=SpringBoard ustacks_at=30 ustacks_ms=8000 ustacks_threads=1 stacks=SpringBoard cpu_gov=0 thermal=2 th_trip=480 th_clear=440 th_critical=600 th_period_ms=250 cpuload=3000 launchd_unsecure_cache=1 ufs_native=0 ufs_write=0" ./bench run
```

Этот вариант позволяет делать снимки экрана через USB во время работы XNU.
С 30-й секунды ядро раз в восемь секунд пишет стек первого потока
SpringBoard в кольцевой буфер сообщений. Ранние записи могут быть вытеснены.

### Результаты на A065

В `123713-run.log` на одном ядре с `phone_first` загрузчик получил
идентификацию из XNUP (`t8030, 828x1792`). Прошли 35 проверок init.
Apple `launchd` выполнил задачи `keybag`, `usermanagerd` и принял кэш
служб. Через 35 секунд после старта в журнале появилось
`Early boot complete. Continuing system boot.` Затем стартовали
SpringBoard и `backboardd`. Последний создал графические поверхности BGRA
828 × 1792. Примерно через полторы минуты на экране появился логотип Apple.
В этом тесте работали SpringBoard (PID 35) и `backboardd` (PID 40).
Анимация достигла 31 кадра/с за последние четыре секунды, затем истёк
таймер в 210 секунд (`loader_return_after expired`). В журнале нет паники.
Этот запуск с `systrace=1` подтвердил работу процессов, но ещё не показал
рабочий стол.

В `172300-run.log` с `systrace=0` ранняя загрузка завершилась через
5,5 секунды. В выводе `/bin/ps -A` видны Apple `launchd.darwin` (PID 1),
SpringBoard (31), `backboardd` (36), `lsd` (53) и PosterBoard (105).
В двух последовательных списках время CPU у `lsd` выросло с 1,89 до 45,33 с.
При выводе с частотой около 31 кадра/с время обработки кадра в драйвере
составляло примерно 30,6 мс. Снимки экрана на 38-й, 150-й и 283-й
секундах побайтно совпали, на всех оставался логотип. Тест завершён
через `bench stop` без паники.

В `173045-run.log` на одном ядре с `fb_threads=1 fb_filter=0 fb_hz=30`
все 35 проверок снова прошли. В двух замерах `ps` время CPU у `lsd` выросло
с 1,90 до 47,18 с. На обоих снимках остался логотип. Тест остановлен
командой `bench stop` без паники.

В `173539-run.log` на `pong_8` XNU подтвердил работу восьми процессоров
(`RRRRRRRR`). Все 35 проверок прошли, ранняя загрузка Apple завершилась,
запустились SpringBoard (PID 32) и `backboardd` (36). Максимум TSENS
составил 56,5 °C. Драйвер снижал частоты. Через 300 секунд сработал
`loader_return_after`, паники не было.

Логотип Apple периодически пропадал и появлялся. В журнале видны разные
PID SpringBoard (в том числе 32 и 651), повторные вызовы `exec` и сообщения
`Client SpringBoard terminated`. К концу прогона перезапуски происходили
примерно каждые шесть секунд. У `backboardd` сохранился PID 36. Период
мигания на глаз и интервал перезапусков не совпадают.

Примерно на 50-й секунде, до первого сообщения о завершении SpringBoard,
CoreData сообщил `database or disk is full` при записи в `/var`. Счётчик
ошибок `ramfs: page allocation failed` достиг 32 768 (`spare 0`,
`pages 11430/253920`). Лимит страниц самого тома ещё далеко.
Это запись во временную файловую систему в RAM. Лимит USB в 4 ГБ
относится к передаче System. Причинная связь с перезапусками SpringBoard
требует отдельной проверки.

В `174327-run.log` с `cpus=7 bootcpu=1` XNU подтвердил семь процессоров
(`RRRRRRR`, CPU1–7), все 35 проверок прошли. Максимум TSENS составил
56,5 °C. Примерно на 95-й секунде снимок USB 1080 × 2412 показал
экран блокировки с датой, часами, надписью `Swipe up to open` и окном
`Arcturus Shader Cache`. GPU оставался выключен. Goodix зарегистрировал
касание в области Hide и начало свайпа вверх от нижней кромки.

Примерно на 82-й секунде CoreData уже сообщал `database or disk is full`.
Счётчик ошибок выделения страниц `ramfs` достиг 4096 при занятых
14 431 из 253 920 страниц. На 112-й секунде завершился SpringBoard
с PID 32. В журнале нет однозначной причины его завершения. Пользователь
видел вращающийся индикатор до конца теста. Рабочий стол не появился.

После перезапуска у SpringBoard с PID 402 десять последовательных замеров
первого потока за 72 секунды совпали. После вычитания сдвига `0x93e8000`
и сверки с dyld cache 24B119 видна цепочка вызовов от
`CSCoverSheetViewController viewDidLoad` через `CHSWidgetDescriptorProvider`
к `CHSChronoServicesConnection cachedExtensionsWithOptions:`. Поток ждал
очередь в `__dispatch_sync_f_slow`. Этот стек описывает ожидание после
перезапуска. Он не объясняет завершение PID 32.

Через 200 секунд сработал `loader_return_after`. Оба многоядерных запуска
завершились возвратом в загрузчик без паники XNU. Телефон возвращён в
штатный bootloader через `fastboot -s xnuloader reboot bootloader`.
Записи на разделы телефона не выполнялись.

### Darwin на A065 с 12 ГиБ

На этой ревизии Pong команда `oem memmap` показала 10 501 МиБ свободной
памяти UEFI в нескольких диапазонах. Самый большой непрерывный диапазон
типа 7 — `[0x840000000, 0xa80000000)`, 9 216 МиБ. Ниже расположен резерв
гипервизора `[0x830000000, 0x840000000)`. Загрузчик выбирает один
диапазон по карте прошивки. Адреса и объём RAM в коде платы не задаются.

В обычной сборке действует предел 7,75 ГиБ для совместимости со старым
ядром. С коммита `919a24a3` начальные таблицы XNU вмещают до 12 ГиБ.
Сборка `--large-memory` разрешает использовать увеличенное окно.
На этом телефоне UEFI подтвердила выделение 9 ГиБ (`claim status 0`).
После резерва в 1 МиБ под журнал паники XNU получает 9 215 МиБ
(`max_mem_actual 0x23ff00000`), в том числе оба диска в памяти.
Выигрыш относительно обычной сборки составил 1 280 МиБ.

**Нужны новое ядро и профиль `pong_darwin`.** Без лимита компрессора
в `175328-run.log` произошла паника `kmem_range_init` при размещении
`kmem_data_private_range`. В этой конфигурации XNU по умолчанию
резервирует для компрессора виртуальный диапазон порядка всей физической
памяти. Для остальных областей ядра не хватило виртуального адресного
пространства. Параметр `vm_compression_limit=131072` ограничивает пул
компрессора до 2 ГиБ при размере страницы VM 16 КиБ. Физическое окно
остаётся прежним. Этот параметр также может быть полезен с обычным
загрузчиком, но отдельно на 7,75 ГиБ он не проверялся.

Для повторения нужны оба исправленных APFS и `identity.bin` из раздела
выше, подготовленные [среда Mu и инструменты сборки](uefi/README.md#повторная-сборка).
Из общего каталога репозиториев при подключённом Pong в штатном fastboot
выполните

```sh
export HAKIOS_DEVICES="$PWD/hakios-pong" BENCH_BOARD=pong
make -C hakios-xnu-kernel kernel-check
uefi-pong/.venv/bin/python hakios-pong/uefi/build.py --large-memory
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
export BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_darwin_defconfig"
export BENCH_RAMDISK="$PWD/ios27/root26-static.apfs" BENCH_IDENTITY="$PWD/ios27/identity.bin"
export BENCH_HOME=fastboot
fastboot boot hakios-pong/build/large-memory/pong-usb.img
fastboot -s xnuloader getvar board
```

После ответа `board: pong` передайте System и запустите XNU. Для теста
без периодических стеков уберите строку с `BENCH_CMDLINE`.

```sh
hakios-xnu-kernel/bench ramdisk "$PWD/ios27/system27-static.apfs"
BENCH_SECS=600 BENCH_FOLLOW=6 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="ustacks=SpringBoard ustacks_at=30 ustacks_ms=8000 ustacks_threads=1 stacks=SpringBoard cpuload=3000" \
  hakios-xnu-kernel/bench run
```

При штатном завершении дождитесь `result: returned` и выполните
`fastboot -s xnuloader reboot bootloader`. Разделы не нужны.

#### Что показал запуск на семи ядрах

В `175644-run.log.live` все семь процессоров работали, 35 проверок
прошли без ошибок. Сохранены 96 снимков журнала за 584 секунды из
запланированных 600. Максимум TSENS составил 57,7 °C. В этих снимках
нет сообщений `database or disk is full` и `ramfs: page allocation failed`.
Относительно старого теста изменились одновременно физическое окно
и резерв компрессора. Вклад каждого изменения по отдельности не измерен.

Пользователь подтвердил рабочий стол, открытие настроек и шторки.
В логе есть запуск `Preferences` и события Goodix. С `gpu=0 metal=0`
используется программная отрисовка без Liquid Glass.

В первом запуске без `CA_DISABLE_ASYNCHRONOUS` при открытии недавних
приложений в 18:03:57 `backboardd[36]` получил
SIGABRT. Перед ним зафиксировано `Assertion failed: (found != slist->end ())`
в `push_surface`, `ogl-context.cpp:1309`. После вычитания сдвига
`0x16d00000` в стеке QuartzCore 24B119 видны
`CA::OGL::AsynchronousNode::retain_surface` и `CA::OGL::ImagingNode::render`.
Затем `runningboardd[31]` завершил SpringBoard (32) и настройки (420).
SpringBoard стартовал повторно с PID 495. На экране остался индикатор
загрузки. Причина нарушения проверки в QuartzCore ещё не установлена.

Пользователь выключил телефон кнопкой питания. Сохранился живой журнал
до 18:06:28, финального лога с возвратом в загрузчик нет. В доступной
части журнала паники XNU нет.

#### Недавние приложения

В [профиле pong_darwin](configs/pong_darwin_defconfig) задано
`caenv=CA_DISABLE_ASYNCHRONOUS=1`. При старте `backboardd` уже имеющаяся
в малом APFS библиотека `libhakios.dylib` передаёт этот параметр
CoreAnimation. Цель — избежать асинхронного пути QuartzCore, в котором
проверка `push_surface` прервала предыдущий тест. Это обход для
программной отрисовки 24B119. Причина отсутствия поверхности в списке
QuartzCore не установлена. Похожий параметр `CA_DISABLE_ASYNC` относится
к `CA::CG::AccelQueue`. Его не задавали.

Достаточно обновить профиль на ПК и повторить запуск выше с теми же
образами. Для проверки найдите в журнале строку
`hakios: caenv: CA_DISABLE_ASYNCHRONOUS=1 for the window server`.
Откройте настройки и календарь, проведите от нижней кромки до середины
экрана и задержите палец. Несколько раз выберите карточку и вернитесь
в «Недавние». При сравнении важны и видимые карточки, и сохранение
процессов. Сразу после сбоя диспетчер процессов может запустить их заново.

На A065 параметр проверен через `BENCH_CMDLINE` до включения в профиль.
Набор аргументов с обновлённым профилем совпал с тестом. CPU1–7 работали
в XNU, CPU0 обслуживал USB. Сохранены `gpu=0 metal=0`. В журнале виден
запуск `Preferences`, `MobileCal` и `Weather`. На снимках видны карточки
настроек, календаря и погоды. Пользователь подтвердил отсутствие чёрного
экрана. На карточке настроек заметна красная полоса с артефактами.

В `224005-run.log` и 98 промежуточных снимках за 600 секунд у
`backboardd` сохранился PID 36, у SpringBoard — 32. Повторения ошибки
`push_surface`, сообщений о заполнении `ramfs` и паники XNU не было.
Максимум TSENS составил 58,1 °C. По истечении таймера загрузчик сообщил
`result: returned 1346866 0`. Телефон вернулся в штатный bootloader.
Проверен один запуск на одном A065.

Отдельно в этом запуске три процесса `Weather` (439, 509, 515)
получили SIGSEGV с одинаковым PC. По стеку после
вычитания сдвига `0x1e3e0000` видны `swift_getObjectType` и VFX.
Это другой процесс и другой стек. Появление карточки приложения
не гарантирует, что оно продолжает работать.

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
EPSS не управлял частотой групп 1 и 2. Проверка `thermal=2` описана [ниже](#профиль-pong_8).

## Батарея через UEFI

С `e3465d1d` пакет выбирает `battery-uefi`, `uefi-charger` и
`uefi-charger-pmic-fg`. Пересоберите [USB-образ с новым загрузчиком](uefi/README.md#повторная-сборка)
и XNU с внешним пакетом. При первом эксперименте на A065 загрузчик передавал
лишний указатель `This` в ChargerEx и считал пустой буфер показанием 0 % при
91 % в Android. Прошивка Pong принимает первым аргументом адрес результата.
Загрузчик проверяет версии протоколов до вызова. Состояние батареи читает
PmicFg, поскольку GetChargingAction возвращал решение о загрузке без данных
батареи, а PmicGlink сообщал `ready=0`. Параметры зарядки не меняются.

Обычный `phone_first` оставляет `battery=0`. При `battery=1` на CPU0 доступен
только начальный снимок. Для повторного опроса каждые пять секунд оставьте
CPU0 загрузчику и запустите XNU на CPU1. После временного `fastboot boot`
проверьте ответ `board: pong` и выполните из родительского каталога

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --battery-test
export BENCH_RAMDISK="$(realpath hakios-pong/build/battery-test.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=76 BENCH_FOLLOW=3 \
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 battery=1" hakios-xnu-kernel/bench run
```

В `121631-run.log` на A065 загрузчик нашёл ChargerEx `0x10004` и PmicFg
`0x10018`. IOKit зарегистрировал `HakiosBattery` с зарядом 70 % и внешним
питанием. Три чтения `kern.hakios.battery_*` с интервалом 6 с дали 70 %,
4082 мВ, 32 °C и ток −194, −170, −188 мА. Отрицательный ток в этом интерфейсе
означает зарядку. `estimated=0` указывает на данные контроллера.
В журнале XNU 13 чтений без ошибок, затем возврат в загрузчик без паники.

Перед серией запусков Android показывал 70 %, 4077 мВ и 32 °C.
После перезагрузки в Android заряд и температура совпали. Напряжение
под стартовой нагрузкой около 2 А было ниже, 3927–3948 мВ.
Знак `current_now` в Android противоположен знаку тока в XNU.

### Ограничения первой версии

- Подтверждено обновление тока. PmicFg может повторять сохранённые при старте
  SOC и температуру. Изменение процента за длительный сеанс пока не проверено.
- Через 60 с загрузчик помечает температуру неизвестной (`-273`), что видно
  в журнале. Защита фонарика при этом считает показания недоступными.
  Прямой вызов ADC для `BATT_THERM` дал 24 °C при 32 °C в Android и PmicFg,
  поэтому этот источник не используется.
- Отключение кабеля, разряд под нагрузкой, ёмкость, циклы и получение новых
  данных через ADSP в этом тесте не проверялись.

## ADSP и SLPI

На A065 проверены три запуска в `phone_first` с одним процессором XNU.
По умолчанию оба DSP выключены. `slpi=1` требует `adsp=1`, поскольку
SLPI запускается после передачи управления питанием ADSP. Связь с каждым
идёт через свой раздел SMEM, SMP2P, GLINK и QRTR. У ADSP прошивка GPR,
поэтому тест пропускает APR. Воспроизведение звука через GPR не реализовано.

### Подготовка теста

Из родительского каталога на подключённом Pong под Android с root сохраните
локальные файлы одной версии прошивки. Для повторной сборки с той же версией
достаточно уже сохранённых файлов. Не добавляйте их и образы RAM-диска в Git.

```sh
umask 077
fw=hakios-xnu-kernel/firmware/pong/fw
mkdir -p "$fw"
adb exec-out su -c 'cd /vendor/firmware_mnt/image && tar cf - adsp.mdt adsp.b[0-9][0-9] slpi.mdt slpi.b[0-9][0-9]' |
  tar -xf - -C "$fw" --no-same-owner --no-same-permissions
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --dsp-test both
export BENCH_RAMDISK="$(realpath hakios-pong/build/adsp-slpi.img)"
```

Сборщик читает таблицы ELF32 из обоих MDT, выбирает непустые загрузочные
сегменты и проверяет размер каждого файла. На тестовой версии в APFS вошли
46 файлов прошивки, образ занял 31 297 536 байт. Ядро проверяет границы
сегментов и читает их обратно после записи в RAM. Подписанные заголовки
передаются в PAS без изменений. Для ADSP адреса пересчитываются по флагу
перемещения MDT с исходной базы `0x86300000` в область `0x85700000`.
Сверить резервирование памяти, каналы GLINK, SMP2P и IPCC можно через
`python3 hakios-pong/check.py --dtb local/pong.dtb`.

Загрузите [свежий USB-образ](uefi/README.md#первый-запуск-на-a065) через
`fastboot boot`. Команды ниже выполняются в той же оболочке после проверки
`fastboot -s xnuloader getvar board` с ответом `pong`.

```sh
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=65 BENCH_FOLLOW=3 \
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 adsp=1 slpi=1 sensors=1 battery=1" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
```

После возврата ядра перезагрузите телефон сразу. Через 180 с без команд
хоста загрузчик перестаёт обслуживать watchdog с таймаутом 30 с.
В паузе между тестами телефон перешёл в Qualcomm CrashDump (USB 900e).
Потребовался аппаратный перезапуск. Запись разделов не использовалась.

Для проверки одного ADSP выберите `--dsp-test adsp`, образ `build/adsp.img`
и уберите `slpi=1 sensors=1`. Для проверки двух DSP без запросов SSC уберите
только `sensors=1`.

### Результаты на A065

- В `123552-run.log` ADSP (PAS 1) зарегистрировал 8 сервисов на узле 5.
  Через `PMIC_RTR_ADSP_APPS` получены заряд 71 %, температура 32 °C и
  обновляемый ток. В `165833-run.log` параллельно с ADSP запущен SLPI
  (PAS 12) с 8 сервисами на узле 9. Оба подтвердили остановку.
- В `170534-run.log` первое чтение через UEFI показало `dsp=0`, затем
  `kern.hakios.battery_from_dsp` стал равен 1. При зарядке ADSP сообщил
  +526000 мкА, XNU показал −526 мА. Заряд 81 %, температура 33 °C,
  589 циклов и ёмкость 3909 из 4600 мА·ч совпали с Android после перезапуска.
- SSC (QMI 400, узел 9, порт 12) вернул 77 ответов и 77 отчётов без отказов
  и ошибок разбора. Списки для всех семи типов датчиков пусты, потоков нет.
  Для запуска с реестром используйте [отдельный образ](#fastrpc-и-датчики).
  Карты памяти FastRPC от ADSP для него не используются.
- На SLPI отправлено 95 и принято 163 датаграммы QRTR. Обмен проверен при
  опросе очередей, счётчики входящих сигналов IPCC остались нулевыми.
  Оба DSP подтвердили остановку, PAS завершил работу, XNU вернулся без
  паники. После перезагрузки Android оба `remoteproc` показали `running`.

## FastRPC и датчики

На Pong реестр датчиков обслуживает домен `sensorspd` на SLPI. В Android
его открывает `sscrpcd sensorspd`. Согласно `drivers/char/adsprpc.c`,
`FASTRPC_INIT_ATTACH_SENSORS` выбирает PD 2. Для первого клиента
`sdsprpc-smd` взят `compute_cb13` из FDT, SID `0x541`, начало диапазона DMA
`0x80000000`. Номер узла в FDT не задаёт аппаратный банк SMMU. В контрольном
запуске ядро нашло свободный банк 5 и отобразило 4 МиБ для FastRPC.
Команда `check.py --dtb` сверяет эти параметры и канал GLINK с деревом Android.

### Снимок Android

Сначала сохраните [прошивки обоих DSP](#adsp-и-slpi) с этого же телефона.
Из родительского каталога на подключённом по ADB Pong под Android выполните

```sh
set -eu
umask 077
snapshot=$(mktemp -d)
mkdir "$snapshot/identity"
adb exec-out su -c 'cd / && tar cf - mnt/vendor/persist/sensors/registry vendor/etc/sensors/config vendor/etc/sensors/sns_reg_config' >"$snapshot/registry.tar"
for name in hw_platform platform_subtype platform_subtype_id platform_version soc_id revision; do
  adb exec-out cat "/sys/devices/soc0/$name" >"$snapshot/identity/$name"
done
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --dsp-test both --sensor-data "$snapshot"
export BENCH_RAMDISK="$(realpath hakios-pong/build/sensors.img)"
```

Снимок содержит индивидуальные калибровки. Храните архив и образ локально.
На проверенном телефоне в снимок вошли 511 файлов и 6 свойств SoC.
Сборщик формирует `/fw/sensors/manifest` и `mtimes` с отметками времени
в секундах в том же порядке (uint64 little-endian). SSC сверяет даты 136
файлов JSON с индексом `/mnt/vendor/persist/sensors/registry/registry/sns_reg_config`.
Перед упаковкой `--sensor-data` проверяет состав JSON в `vendor/etc/sensors/config`
и их ненулевые даты изменения по этому индексу. При расхождении повторите
съёмку целиком на том же устройстве. При нулевых датах прошивка повторно
обрабатывала конфигурацию. Также важны пустой файл `sensors_registry`
и доступ к `sns_reg_version` через путь относительно каталога реестра.

### Запуск и проверка

Используйте [свежий USB-загрузчик](uefi/README.md#первый-запуск-на-a065)
через `fastboot boot`. Проверьте ответ `board: pong` и в той же оболочке запустите

```sh
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=288 BENCH_FOLLOW=3 BENCH_HOME=fastboot \
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 adsp=1 slpi=1 sensors=1 battery=1" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
```

В `175824-run.log` на A065 XNU вернулся без паники, оба DSP подтвердили
остановку, PAS завершил работу. Для этого запуска `next2: NOT ANSWERED`
при остановке означает отмену ожидающего запроса слушателя. В следующей
сборке это сообщение подавлено при штатной отмене.

- FastRPC обслужил 2704 вызова и 552 чтения. Отсутствующих файлов не было.
  320 запросов отклонены, в журнале видны повторные попытки создать
  `temp.json`. Реестр доступен только для чтения. Изменения на телефон
  не сохраняются.
- SSC обнаружил акселерометр, гироскоп, магнитометр, освещённость,
  приближение и шагомер (`found=63`). Жест поднятия не обнаружен.
  Через QMI пришло 6676 отчётов и 38 ответов без отказов и ошибок разбора.
- В этом запуске PID 1 запрашивал через `kern.hakios.sensors_wanted` оба потока
  LSM6DSO, читал счётчики из `kern.hakios.motion` и восстанавливал исходную
  маску. При запросе 50 Гц хаб сообщил 52 Гц. На последнем совместном
  чтении было по 1631 отсчёту. После восстановления маски продолжил
  работать акселерометр. Итог за весь запуск — 4994 и 1635 отсчётов
  соответственно. Эти числа подтверждают передачу данных, точность
  и калибровка не проверялись.

### Освещённость STK3BCX

В двух запусках с нулевыми датами JSON после подписки на `ambient_light`
(сообщение 514, on change) аварийно завершался `sensor_process` на SLPI.
В `175516-run.log` подписку отложили примерно на 13 с после обнаружения,
но через 67 мс после неё всё равно произошёл сбой. С датами из Android
и отложенной подпиской в `180530-run.log` получено 324 отсчёта освещённости.

При попытке немедленной подписки с исправленными датами телефон попал
в minidump. Журнал `180752-run.log.live` обрывается при обработке реестра
до подтверждения самой подписки. В сохранённом дампе не найдено читаемого
сообщения о причине сбоя XNU или SLPI. Связь этого сбоя с подпиской
не доказана.

В первых тестах STK3BCX маска `stream-mask = <0x0b>` разрешала акселерометр,
гироскоп и освещённость. Параметр `als-start-delay-ms = <10000>` откладывает
первую подписку на свет на 10 с после обнаружения. Это проверенный обходной
путь. Минимальную задержку и причину сбоя внутри прошивки пока не установили.
Акселерометр начинает работать сразу, повторная подписка проходит без задержки.

Для проверки PID 1 сохраняет начальный запрос. После запуска STK3BCX он
отключает освещённость, оставляет оба потока LSM6DSO и шагомер, проверяет
остановку счётчика освещённости и снова включает световой датчик.
После сообщения `sensor-test: ALS startup, pause and restart OK` тест
проверяет шагомер, затем магнитометр и приближение. В конце он возвращает
исходную маску.
Фактические потоки и счётчики видны в `kern.hakios.motion`. Поле `sensors_wanted`
содержит запрос до применения маски.
При первом отсчёте `hw.backlight.als` меняется с `virtual` на `stk_stk3bcx`.
Значение `hw.backlight.lux` дано в миллилюксах и сохраняется на паузе.
Автояркость и точность показаний в этом тесте не проверяются.

Два последовательных запуска на A065 с `phone_first` и одним ядром прошли
без паники. В обоих случаях счётчик освещённости на паузе оставался постоянным.

| Журнал | На паузе | Всего STK3BCX | Акселерометр | Гироскоп |
| --- | ---: | ---: | ---: | ---: |
| `220100-run.log` | 72 | 433 | 3421 | 1429 |
| `220335-run.log` | 64 | 425 | 3372 | 1423 |

В каждом запуске SSC принял все ответы без ошибок разбора. FastRPC выполнил
552 чтения без пропавших файлов. Для реестра только для чтения осталось
320 отказов. SLPI подтвердил остановку (`stop ack 1, PAS shutdown ok`),
ADSP тоже штатно остановился. После выхода XNU телефон вернули в bootloader.

### Автояркость STK3BCX

Профиль [`pong_auto`](configs/pong_auto_defconfig) расширяет `phone_first`.
На одном ядре он включает ADSP, SLPI и SSC, развёртку дисплея, аппаратную
яркость (`backlight=2`) и автоматическую регулировку (`bl_auto=1`).
Для датчика нужны обе прошивки DSP и [снимок реестра с этого телефона](#снимок-android).
Для своего образа с этими файлами задайте из родительского каталога

```sh
export BENCH_DEFCONFIG="$(realpath hakios-pong/configs/pong_auto_defconfig)"
```

До первого отчёта SSC общий драйвер использует 300 лк и источник `virtual`.
При появлении `stk_stk3bcx` он плавно меняет яркость по показаниям датчика.
Небольшие колебания освещённости сглаживаются.

Начиная с ядра `383e4dc8`, профиль задаёт `bl_auto_offset=150`. Сдвиг на 150
делений шкалы 0–1000 добавляет 15 процентных пунктов. При 0, 10, 100 и 300 лк целевые
уровни составляют 21%, 37%, 56% и 68%. Предел остаётся 100%, значение DCS
не превышает 4079. Драйвер не включает HBM. Для исходной кривой добавьте
`bl_auto_offset=0` в `BENCH_CMDLINE`. Старые ядра игнорируют этот параметр.

При включённой автоматике запись в `hw.backlight.level` заменяет сдвиг профиля
пользовательской поправкой. Запись нуля в `hw.backlight.auto`
сбрасывает сдвиг и возвращает ручной уровень (`bl_level=480` при старте).
При повторном включении через `hw.backlight.auto=1` снова действует сдвиг
профиля. В базовом `phone_first` управление яркостью выключено.

#### Проверка автояркости на экране

Пересоберите `sensors.img` со [снимком Android](#снимок-android), сохранив
`HAKIOS_DEVICES`, `BENCH_KERNEL` и `BENCH_RAMDISK` из инструкции. После
свежего `fastboot boot` и проверки `board: pong` выполните

```sh
BENCH_BOARD=pong BENCH_DEFCONFIG="$(realpath hakios-pong/configs/pong_auto_defconfig)" \
  BENCH_SECS=150 BENCH_FOLLOW=3 BENCH_HOME=fastboot \
  BENCH_CMDLINE="rd=md0 console_screen=1 auto_live=1 bl_auto=0" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
```

В этом примере `bl_auto=0` позволяет проверить переход из ручного режима.
PID 1 ждёт до 45 секунд, пока SSC начнёт передавать данные STK3BCX, затем
включает автоматику на 90 секунд и проверяет возврат к исходному уровню
и коду DCS. Уберите `bl_auto=0`, чтобы включить автоматику сразу при
старте и оставить её включённой после теста. Флаг `auto_live=1` выбирает
только индикацию и проверку вместо обычной последовательности тестов
датчиков с паузами подписок. Драйверу этот флаг не нужен.

Когда появится `LIVE`, прикройте верх экрана на 8–10 секунд, затем поверните
его к лампе и верните на стол. Крупные цифры показывают округлённый процент
шкалы яркости. В журнале `mlx` дан в миллилюксах, `shown` — в тысячных
шкалы, `raw` — последний успешно отправленный код DCS 0x51. Во время
плавного перехода драйвер обновляет `shown` до отправки команды, а `raw`
после неё. Тест повторяет чтение, если пара расходится с расчётом
`bl_level_to_raw` для диапазона 10–4079. Измерений яркости в нитах нет.

На A065 с одним ядром первый тест (`121252-run.log`) показал видимое
затемнение под ладонью и повышение яркости под лампой. В трёх из 179 пар
`shown` и `raw` попали разные стадии перехода. После добавления повторного
чтения в `121719-run.log` с `bl_auto=1` все 179 пар совпали с расчётом.
Оба запуска выполнялись с исходной кривой на ядре `5be49fc5`.

| Журнал | Сдвиг | Освещённость, лк | Уровень шкалы | Код DCS |
| --- | ---: | ---: | ---: | ---: |
| `121252-run.log` | 0 | 0 | 6,0% | 19 |
| `121252-run.log` | 0 | 165,418 | 47,3% | 798 |
| `122137-run.log` | +150 | 0,434 | 23,3% | 178 |
| `122137-run.log` | +150 | 142,750 | 59,8% | 1327 |
| `122137-run.log` | +150 | 0,481 | 24,7% | 198 |

Это отдельные замеры при разном освещении. Из-за сглаживания уровень
может отставать от текущих показаний датчика. В `122137-run.log` на ядре
`383e4dc8` тест включил автоматику из ручного режима, прочитал `offset=150`
и получил 179 согласованных пар. В конце тест подтвердил сброс поправки и
возврат к ручным 48% (код 823). SSC получил 1089 отсчётов освещённости.
Оба DSP остановились штатно. XNU восстановил код 1024 для загрузчика
и вернулся без паники. Телефон перезагрузили в штатный bootloader.

### Шагомер QTI

Шаги считает `pedometer` на SLPI. Конфигурация Android находится в
`vendor/etc/sensors/config/sns_pedometer.json`. Маска `stream-mask = <0x3f>`
в `pong/board.dts` добавляет к пяти проверенным потокам шагомер (бит 5).
Ядро запрашивает его при запуске SSC с реестром. Жест поднятия (бит 6)
в маску не входит.

В `kern.hakios.motion` смотрите `sample[HAKIOS_MOTION_STEPS]`. Поле `count`
содержит число отчётов. Число шагов хранится в `v[0]` как биты `float`.
При подписке SSC присылает событие 775 с нулём. Во время движения
приходят события 1028 с накопленным значением в поле 1 (целое protobuf).
В первом тесте `222810-run.log` в журнале видны значения 1, 2, 3, 4,
но до обработки 1028 число шагов у PID 1 оставалось нулевым.

Начиная с запуска XNU, оставьте телефон в покое до строки
`sensor-test: walk in place`. Затем сделайте 20 шагов на месте, держа
телефон у бедра, и положите его. Не натягивайте USB-кабель. В течение
минуты PID 1 печатает число отчётов `reports`, шагов `steps` и прирост
от начала замера `delta`. После паузы на 5 секунд тест проверяет, что
новая подписка даёт свежий отсчёт. Сравнивайте значения в пределах
одной подписки.

В `223123-run.log` с ядром `5be49fc5` на A065 (`phone_first`, одно ядро)
первый отчёт был нулевым. За 45 секунд проверки освещённости новых
отчётов не поступило. Во время движения PID 1 увидел рост с 0 до 15 шагов
за 16 отчётов с учётом начального. Последние пять чтений дали одно и то же
значение. После отключения поток остановился, а после повторной подписки
пришёл отчёт №17 с нулём. Для непрерывного подсчёта сохраняйте бит шагомера
при изменении остальных подписок. Накопление шагов между сеансами и
передача в Health в этом тесте не проверяются.

С шестью одновременными подписками (`streaming=0x3f`) после перезапуска
шагомера получено ещё 17 шагов, всего 34 отчёта с двумя начальными нулями.
Число шагов по внешнему эталону не сверяли. Для приближения в этом запуске
наблюдалось только «далеко», пауза и повторная подписка прошли. В конце
запуска SSC сообщил 35 170 отчётов и 71 ответ без отказов и ошибок разбора.
Оба DSP остановились штатно, XNU вернулся без паники.

### Шагомер на экране

Для проверки шагомера отдельно используйте тот же `sensors.img` со снимком
реестра и переменные из [инструкции по сборке](#снимок-android).
После свежего `fastboot boot` и проверки `board: pong` выполните

```sh
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=145 BENCH_FOLLOW=3 BENCH_HOME=fastboot \
  BENCH_CMDLINE="rd=md0 cpus=1 bootcpu=1 adsp=1 slpi=1 sensors=1 battery=0 console_screen=1 steps_live=1" \
  hakios-xnu-kernel/bench run
fastboot -s xnuloader reboot bootloader
```

Дождитесь `LIVE` и трёх крупных цифр. В течение 90 секунд PID 1 читает
счётчик SLPI каждые 100 мс, не прерывая подписку. Сделайте серию обычных
шагов на месте, держа телефон у бедра, затем положите его. Посмотрите,
на каком числе остановился счётчик. Хаб может прислать сразу несколько
обновлений между опросами. После `DONE` число на экране зафиксировано,
хотя ядро продолжает получать события до конца сеанса. Если данные
перестали поступать из-за отключения потока, тест показывает
`SENSOR UNAVAILABLE`.

В `120648-run.log` на A065 счётчик перешёл с 0 сразу на 6, затем дошёл до 27.
За последние 43 секунды число не изменилось. На снимках экрана из
`xnuloader` видны `000` и `027`, итоговое значение совпало с журналом
SSC (28 отчётов с учётом начального нуля). Это проверка индикации,
точность распознавания отдельных движений не измерялась. Оба DSP
остановились штатно, XNU вернулся без паники.

### Магнитометр MMC56x3x

Поток `mag` обслуживает SLPI. Конфигурация Android находится в
`vendor/etc/sensors/config/cape_qrd_mmc56x3x_0.json`. В первом тесте магнитометра
маска `stream-mask = <0x1f>` разрешала акселерометр, гироскоп, магнитометр,
освещённость и приближение. Для подписки добавьте к текущему запросу
`kern.hakios.sensors_wanted` бит `1u << HAKIOS_MOTION_MAG`. По умолчанию
магнитометр выключен.

В `kern.hakios.motion` смотрите `sample[HAKIOS_MOTION_MAG]`. В `v[0..2]`
лежат битовые представления трёх значений `float` в мкТл. PID 1 раз в
секунду выводит последний вектор в нТл, счётчик отсчётов и время на хабе
(`hub_time`, 19,2 МГц). Частоту между двумя чтениями одного непрерывного
потока можно вычислить как `Δcount × 19200000 / Δhub_time`.

После `sensor-test: rotate the phone` оставьте телефон на несколько секунд
неподвижным, поверните его, наклоните и верните в исходное положение
за 45 секунд. Затем тест останавливает поток на 5 секунд и проверяет
счётчик после завершения передачи оставшихся данных. При повторной подписке
тест ждёт роста счётчика и времени хаба. После 10 секунд проверки поток
остаётся включённым на время теста приближения.

В `175516-run.log` с нулевыми датами конфигурации магнитометр ответил
событием 130 без отсчётов. В запуске `221842` с проверенным реестром Android
и подпиской после теста освещённости хаб определил `mmc56x3x` от `memsic`
и дважды сообщил режим NORMAL, 50 Гц. Влияние времени подписки и дат
файлов по отдельности не проверяли.

| Этап | Номера отсчётов в журнале PID 1 | Частота по времени SSC |
| --- | --- | ---: |
| Поворот и наклон | 44–2256 | 50,00 Гц |
| После повторной подписки | 2310–2762 | 50,00 Гц |

На первом этапе размах X, Y, Z по ежесекундным чтениям составил 53,5,
71,7 и 74,2 мкТл. После поворота и возврата разница между первым и последним
векторами составила 11,9 мкТл. Модуль исходного поля был 534–574 мкТл.
В тесте нет компенсации постоянного смещения или проверки курса по эталону.
Для компаса требуется отдельная проверка калибровки.

За весь запуск `phone_first` с одним ядром получено 6523 отсчёта магнитометра.
С маской `0x1f` одновременно работали все пять потоков. После поворота
телефона проверены также приближение, остановка и повторная подписка.
SSC принял 27 229 отчётов и 67 ответов без отказов и ошибок разбора.
Оба DSP подтвердили остановку. XNU вернулся без паники.

В этом запуске `bench` получил пустой результат и закончил чтение раньше
времени. В `221842-run.log` только начало сеанса. Полный журнал сохранён
через `fastboot -s xnuloader oem log` и `get_staged` в `221842-recovered.log`.
В нём есть `kernel returned` и `== END OF LOG ==`. После подтверждения
`reboot bootloader` загрузился Android. Телефон вернули через
`adb reboot bootloader` и проверили `product: taro` и `is-userspace: no`.

### Приближение STK3BCX

В первых тестах приближения маска `stream-mask = <0x1b>` разрешала четвёртый поток,
`HAKIOS_MOTION_PROXIMITY` (бит 4). По умолчанию он выключен. Для подписки
добавьте этот бит к текущему запросу `kern.hakios.sensors_wanted`. События
приходят при подписке и смене состояния. В `kern.hakios.motion` смотрите
`sample[HAKIOS_MOTION_PROXIMITY]`. Сравните `count` со значением до подписки,
поскольку после остановки сохраняется предыдущее показание. В новом событии
`v[0]` показывает приближение (1) или удаление (0), а `v[1]` содержит
показание датчика без пересчёта в сантиметры.

После сообщения `sensor-test: cover and uncover` оставьте верх экрана открытым,
затем прикройте его ладонью на 2–3 секунды и уберите руку. Повторите несколько
раз за минуту. PID 1 читает `kern.hakios.motion_ring` раз в секунду, чтобы
видеть и быстрые переходы между опросами. Затем он выключает приближение
на 5 секунд и после повторной подписки ждёт нового события до 10 секунд.
Тест проверяет смену состояний отдельно от перезапуска потока.

В `221006-run.log` на A065 пришли начальное состояние и четыре пары
«близко → далеко». При этом `motion.streaming` показывал `0x0b` вместо `0x1b`.
SSC передал режим NORMAL без поля частоты. Раньше драйвер подтверждал
активность только при получении этого поля. С ядра `5cbf2c8f` для датчиков,
которые сообщают об изменениях, достаточно первого отсчёта активной подписки.
Это не касается одноразовых жестов.

В `221310-run.log` с `phone_first` и одним ядром маска `0x1b` подтвердилась
до паузы и после неё. Получены 12 событий приближения — начальное «далеко»,
пять пар «близко → далеко» и новое «далеко» после повторной подписки.
Обе проверки `far-near-far OK` и `proximity pause and restart OK` пройдены.
За тот же запуск получены 7101 отсчёт акселерометра, 5388 гироскопа и 1069
освещённости. SSC не сообщил об отказах или ошибках разбора. Оба DSP штатно
остановились, XNU вернулся без паники. Проверен поток событий до PID 1.
Управление экраном во время звонка в этот тест не входит.

## Фонарик PM8350C

С ядра `c0c1e4c3` драйвер читает из `torch { }` маску каналов и предел тока
на каждый светодиод. Для A065 маска `0x09` выбирает каналы 0 и 3.
Предел 75 мА взят из показаний Android при включении обычного фонарика.
Шаг 12,5 мА даёт шесть ненулевых уровней. На телефоне проверены два уровня
по 12,5 и 37,5 мА на светодиод. Это расчёт по настройкам
контроллера. Измерений амперметром не было.

По умолчанию в `phone_first` фонарик выключен. Для чтения без записи задайте
`torch=1` с обычным тестовым диском. Для управления через `/dev/hakios-torch`
нужен `torch=3`. Уровень передаётся числом `uint32_t` от 0 до 1000, где
0 выключает свет. При чтении возвращается применённый запрос. Параметр
`torch_max_s` ограничивает время непрерывной работы программно. Без него
в режиме 3 таймера нет. При `battery=0 adsp=0` температура батареи недоступна.
Во время теста драйвер следил за флагами модуля и температурной тревогой PMIC.

### Повторение на A065

Соберите XNU с пакетом Pong. Для каждой проверки нужен новый сеанс
[`fastboot boot`](uefi/README.md#первый-запуск-на-a065) с ответом `board: pong`.
Программа на отдельном диске `torch-test.img` ждёт 5 секунд после открытия
устройства, просит уровни 167 и 500, затем 0. Для каждого уровня она читает
ответ драйвера. Файлы прошивки не нужны.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --torch-test
export BENCH_RAMDISK="$(realpath hakios-pong/build/torch-test.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=22 BENCH_FOLLOW=3 \
    BENCH_CMDLINE="rd=md0 cpus=1 torch=3 torch_max_s=2" hakios-xnu-kernel/bench run
```

### Результаты 28 декабря 2026 года

| Запуск | Наблюдение |
| --- | --- |
| `torch=1` | Арбитр SPMI на шине 0, владелец EE 0. Модуль `0x2ee` на канале 450, тип `0x18`, подтип `0x07`. Температурная тревога `0x20a` на канале 438, стадия 0. |
| `torch=3 torch_max_s=2` | Подтверждены визуально слабый свет, повышение яркости и выключение. Чтение вернуло 167, 500 и 0. Драйвер отключил свет по запросу через 1,325 с. |
| `torch=3 torch_max_s=1` | Смена яркости не сбросила таймер. Через 1,009 с от включения записано `the limit: off`, затем программа прочитала 0. |

Оба запуска с включением завершились сообщением
`enable 0x00, channels 0x00, target 0x00 (dark)`. Все три раза XNU
вернулся в загрузчик без паники. Проверен интерфейс фонарика из тестового
PID 1. Вспышка камеры, управление из Пункта управления iOS и длительная
работа на максимальном уровне пока не проверялись.

## Вибромотор AW86927

Поддержка доступна с `hakios-xnu-kernel` на `b49e0fc5`. Профиль `phone_first`
по умолчанию оставляет `haptic=0`. Для проверки нужна собственная копия
`/vendor/firmware/haptic_ram.bin` из Android в `hakios-xnu-kernel/firmware/pong/fw/`.
На проверенном A065 файл занимает 968 байт. Первые четыре байта содержат
контрольную сумму и адрес. Остальные 964 байта драйвер записывает в ОЗУ чипа
с адреса `0x800` и целиком сверяет чтением.

В банке Pong коротким импульсам соответствуют номера 1–3, повтору соответствует
номер 4. Назначение взято из `drivers/misc/haptic_hv/haptic_hv.c` Android.
В режиме RAM HakiOS оставляет повышающий преобразователь в обходном режиме.
Частота и сила ощущений могут отличаться от Android. При `keep-f0` драйвер
проверяет калибровку до и после настройки, не записывает регистр `0x79` и
пропускает воспроизведение, если при запуске чип удерживается в сбросе.

### Проверка на одном ядре

После сборки XNU с пакетом Pong создайте отдельный диск. Обычный
`test-root.img` остаётся на месте. Для запуска нужен свежий сеанс
[`xnuloader`](uefi/README.md#первый-запуск-на-a065) с ответом `board: pong`.
Выполните из родительского каталога репозиториев

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py --haptic-test --fw haptic_ram.bin
export BENCH_RAMDISK="$(realpath hakios-pong/build/haptic-test.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=26 BENCH_FOLLOW=3 \
    BENCH_CMDLINE="rd=md0 cpus=1 haptic=5" hakios-xnu-kernel/bench run
```

Программа ждёт появления `/dev/hakios-haptic`, даёт 6 секунд на подготовку
и отправляет два коротких запроса и один длиннее с паузами по 0,8 с.
Затем запускается обычная тестовая оболочка. В логе ожидаются `3 taps`
и `1 vibrations`. Каждый запрос начинается с короткого эффекта № 1.
Когда третий длится более 60 мс, драйвер переходит на повтор № 4.
Предел непрерывной вибрации составляет 1000 мс.

### Результаты A065 от 28 декабря 2026 года

| Режим | Наблюдение |
| --- | --- |
| `haptic=2` | GPIO 99 уже в высоком состоянии. На `0x5a` получен ID `0x9270`. |
| `haptic=3` | Четыре эффекта записаны и прочитаны обратно без расхождений. Мотор не запускался. |
| `haptic=4 haptic_effect=1` | Один импульс, возврат в ожидание за 52 мс по таймеру драйвера. |
| `haptic=5`, два запуска | Сохранены разные значения калибровки `0x06` и `0x05`. В обоих запусках поступило 10 320 кадров. Повтор № 4 остановился через 206 и 207 мс соответственно. Чип вернулся в ожидание, при выходе XNU переведён в сброс. |

В предварительных запусках с уровнями 3 и 4 драйвер записывал калибровку
из предыдущего старта Android. На уровне 4 регистр уже содержал `0x05`
вместо сохранённого `0x06`. Оба запуска уровня 5 выполнены с окончательным
`keep-f0`, без отдельного файла калибровки. Все запуски завершились возвратом
в USB-загрузчик без паники. Проверен интерфейс драйвера из тестового PID 1.
Отклик UIKit и Core Haptics в системе со SpringBoard пока не проверялся.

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

## Профиль pong_8

[Внешний профиль](configs/pong_8_defconfig) для коротких проверок драйверов
на A065 наследует `phone_first`. Используйте ядро с исправлением парковки
`c298f5da` и поддержкой `cpu_spill=1` из `7cb88dee`. Включены восемь ядер,
управление частотами по нагрузке, парковка малых ядер, TSENS, RTC, кнопки и
Goodix. DDR остаётся под управлением прошивки. Доступ через нативный драйвер
UFS и запись отключены. Сам `phone_first` остаётся одноядерным.

Из общего каталога репозиториев для обычного запуска выполните следующие команды.
Как и в [первом тесте](#xnu-на-телефоне), нужен свежий сеанс `fastboot boot`
с `board: pong`. Перед каждым повтором заново загрузите USB-образ в RAM.

```sh
export HAKIOS_DEVICES="$(realpath hakios-pong)"
export BENCH_BOARD=pong BENCH_DEFCONFIG="$(realpath hakios-pong/configs/pong_8_defconfig)"
export BENCH_KERNEL="$(realpath xnu-12377-hakios/BUILD/obj/mach.development.bcm2837)"
python3 hakios-pong/ramdisk.py
export BENCH_RAMDISK="$(realpath hakios-pong/build/test-root.img)"
hakios-xnu-kernel/bench ramdisk none
BENCH_SECS=24 BENCH_CMDLINE="rd=md0" hakios-xnu-kernel/bench run
```

**В обычном профиле `thermal=1` только читает температуру.** Частоты выбирает
`cpu_gov=1` по нагрузке. Для длительной полной нагрузки используйте отдельный
тест с активным ограничением. В режиме `thermal=2` драйвер температуры сам
управляет запросами EPSS, поэтому ядро отключает регулятор по нагрузке.
Пороги ниже выбраны для эксперимента, штатные пороги ядра не менялись.

```sh
# С тем же окружением после нового fastboot boot
python3 hakios-pong/ramdisk.py --cpu-test
limits="cpu_gov=0 thermal=2 th_trip=480 th_clear=440 th_critical=600 th_period_ms=250"
hakios-xnu-kernel/bench ramdisk none
BENCH_RAMDISK="$(realpath hakios-pong/build/cpu-test.img)" BENCH_SECS=55 \
    BENCH_CMDLINE="rd=md0 cpuload=1000 $limits" hakios-xnu-kernel/bench run
sed '/loader_return_after expired/q' hakios-xnu-kernel/logs/last.log | \
    grep -E 'all 8 processors|cpu_spill=1 enabled|cpu-test:|tl: [ukh] |held back|panic\(cpu'
```

Для короткой проверки регулятора по нагрузке на том же тестовом диске
используйте `BENCH_CMDLINE="rd=md0 cpuload=1000"` без `$limits`.
Остановка при 60 °C на тестовом диске действует в обоих режимах.

### Почему регуляторы частоты работают раздельно

В HakiOS `e89812b2` сочетание `cpu_gov=1 thermal=2` даёт тот же результат для
CPU, что и `cpu_gov=0 thermal=2`. Функция [`gov_start()`](https://github.com/xirthas/hakios-xnu-kernel/blob/e89812b23524c89e47a3854a24f02e66d5739371/drivers/board/cpufreq.c#L519-L540)
при `thermal >= 2` пропускает запуск регулятора по нагрузке. Это ограничение
реализации HakiOS. В режиме `thermal=1` профиль `pong_8` сохраняет управление
по нагрузке, но программного ограничения частоты по показаниям TSENS нет.

На Pong и `gov_set()`, и [`apply()`](https://github.com/xirthas/hakios-xnu-kernel/blob/e89812b23524c89e47a3854a24f02e66d5739371/drivers/board/thermal.c#L228-L243)
пишут в один регистр EPSS `PERF_STATE` каждой группы CPU. Каждый драйвер
запоминает последнюю запрошенную строку таблицы частот отдельно. Если просто
убрать проверку в `gov_start()`, регулятор нагрузки сможет перезаписать
термоограничение. Пока температура остаётся на той же ступени, термодрайвер
может считать, что нужная строка уже выбрана, и пропустить повторную запись.

**Возможная доработка общего ядра, пока не реализована.** В Android для SM8475
драйвер `drivers/thermal/cpufreq_cooling.c` задаёт верхнюю границу через
`FREQ_QOS_MAX`. В HakiOS можно аналогично разделить запрос по нагрузке и
температурный предел. Для каждой группы один обработчик записывал бы в EPSS
меньшую из двух частот при изменении любого из этих значений. Например, при
лимите CPU7 в 1996 МГц запрос 2995 МГц снизился бы до 1996 МГц, а запрос
787 МГц в простое сохранился бы. После охлаждения частота снова зависела бы
от текущей нагрузки. В приведённых ниже тестах оба режима проверены отдельно.

### Результаты на A065

XNU стартует на CPU0 в группе CPU0–3. По умолчанию Edge предпочитает эту
группу для новых потоков и разрешает перенос с больших ядер на малые.
При `cpu_spill=1` ядро применяет ту же политику в обратном направлении,
если в системе две группы E и P и загрузочное ядро относится к E. Политика
реального времени сохраняется. Парковка меняет рекомендации планировщику.
Все восемь CPU остаются онлайн.

| Локальный лог | Наблюдение |
| --- | --- |
| `221141-run.log` | До исправлений за 30 с нагрузки зафиксировано 370 подключений малых ядер. Когда работа переходила на них, драйвер принимал простой больших ядер за спад нагрузки. |
| `221309-run.log` | С выключенной парковкой обычные потоки загружали CPU0–3 примерно на 100 %, CPU4–7 почти простаивали. |
| `221442-run.log` | После учёта суммарной занятости всех CPU малые ядра подключились один раз и вернулись в парковку после теста. Без `cpu_spill` работа оставалась на CPU0–3. |
| `221824-run.log` | С `cpu_spill=1` и `cpu_gov=1` все восемь CPU достигли 100 %. Запросы EPSS выросли с 300/633/787 до 1804/2496/2995 МГц и вернулись к минимуму. Через ~8 с тест остановил нагрузку при 60,1 °C. |
| `221949-run.log` | При `thermal=2` и порогах 48/44 °C все потоки завершились за 30,013 с. В 29 полных секундных замерах все CPU были заняты на 100 %. Пик TSENS составил 51,7 °C. Запросы снизились до 806/1440/1996 МГц (строки 4/7/10). После нагрузки драйвер вернул строки 13/16/19 и малые ядра снова припарковались. |
| `222113-run.log` | Обычный `test-root.img` запустил оболочку без нагрузки. Все восемь ядер зарегистрированы, малые остались припаркованы. Через 24 с ядро вернулось в загрузчик без паники. |

В отдельной проверке гистерезиса (`220925-run.log`, `membench=2`, пороги
39/37,5 °C, период 500 мс) при 40,4 и 39,6 °C запросы снижались на одну
строку до 1670/2342/2918 МГц. Оба раза при 37,4 °C вернулись верхние строки.
Частоты приведены по полю `asked` для CPU0–3, CPU4–6 и CPU7.
Фактические частоты под аппаратными ограничениями могут отличаться.
Счётчики взяты до первого `loader_return_after expired`, поскольку часть
журнала выводится повторно. Эти прогоны не проверяют длительную стабильность
при штатных температурных порогах или работу SpringBoard.

## Дисплей и яркость

На A065 с Visionox NT37705 проверены счётчики развёртки INTF1, аппаратная яркость
через DSI0 и выбор частоты при загрузке. Нужна сборка ядра с `b7ac23f8` и
[описанием панели](pong/board.dts). В обоих профилях дисплей по умолчанию
остаётся в режиме загрузчика с `fb_scan=0 backlight=0`.

Задайте `HAKIOS_DEVICES`, `BENCH_KERNEL` и `BENCH_RAMDISK` по разделу
[XNU на телефоне](#xnu-на-телефоне). Для каждого запуска используйте свежий
сеанс `fastboot boot hakios-pong/build/pong-usb.img` из штатного fastboot.
Находясь в родительском каталоге репозиториев, выполните команды ниже.
Можно заменить `panel_hz=60` на `panel_hz=90` или `panel_hz=120`.

```sh
fastboot -s xnuloader getvar board  # ожидается pong
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=22 BENCH_FOLLOW=3 \
    BENCH_CMDLINE="rd=md0 fb_scan=1 backlight=2 bl_level=480 panel_hz=60" \
    hakios-xnu-kernel/bench run
grep -E 'panel:|panel scan:|backlight:|a shell on the console' hakios-xnu-kernel/logs/last.log
```

- `fb_scan=1` включает измерение развёртки. Для диагностики DSI без отправки команд панели добавьте `backlight=1` и опустите `panel_hz`.
- `backlight=2` разрешает аппаратное управление. Уровень `bl_level` задаётся от 0 до 1000. Для ручной яркости DCS 0x51 передаёт два байта старшим вперёд, диапазон 10–4079 заканчивается перед HBM.
- `panel_hz` выбирает начальный режим при старте XNU. Без него сохраняется частота загрузчика. Для теста на восьми ядрах задайте `BENCH_DEFCONFIG="$PWD/hakios-pong/configs/pong_8_defconfig"`.

### Результаты на A065

Контрольные запуски с тестовой оболочкой, `gpu=0` и `ufs_native=0 ufs_write=0`.
В таблице приведены периоды в микросекундах. INTF1 считает кадры контроллера,
TE измеряется независимо по фронтам сигнала панели на GPIO 86.

| Локальный лог | Профиль | Запрос | Калибровка MiniIOMobileFramebuffer | INTF / TE перед выходом | Возврат загрузчику |
| --- | --- | --- | ---: | ---: | --- |
| `013811-run.log` | `phone_first` | 60 Гц | 17302 | 17299 / 17304 | 120 Гц, 8646 / 8652 |
| `013958-run.log` | `phone_first` | 120 Гц | 8646 | 8659 / 8654 | исходный режим, без переключения |
| `014052-run.log` | `pong_8` | 60 Гц | 17297 | 17302 / 17303 | 120 Гц, 8652 / 8651 |

Все три запуска дошли до оболочки и вернулись без паники. Считывание кадра заняло
6030 мкс. По таймеру XNU измерено около 57,8 и 115,6 Гц при номиналах 60 и
120 Гц. Эти величины описывают развёртку. FPS приложений и SpringBoard здесь
не проверялись.

В двух одноядерных запусках временная программа на RAM-диске записала в
`hw.backlight.level` значения 300 → 680 → 480. В обоих режимах `shown` достиг
каждой цели, а `raw` показал переданные значения 300 → 1753 → 823.
Изменение яркости также подтверждено визуально. Штатный тестовый диск сам
яркость не меняет. При выходе во всех трёх случаях драйвер отправил
заранее выбранный уровень 1024. Исходная яркость UEFI с панели не считывалась.

### Как переключается панель

Источник команд в Android — `dsi-panel-nt37705-visionox-dsc-fhd-plus-120hz-cmd.dtsi`.
Проверка `check.py --dtb` сверяет пакеты `qcom,mdss-dsi-timing-switch-command`
с активной панелью в FDT. Режимы 60 и 120 Гц используют одинаковые параметры
PHY и частоту линии 897 МГц. При 90 Гц частота линии та же, но в FDT отличаются параметры PHY.

Одних команд DSI оказалось недостаточно. В режиме 60 Гц после шести пакетов
драйвер на 100 мс переводит SDE на подачу кадра по каждому второму импульсу TE.
Когда панель замедляет TE, драйвер снова подаёт кадр по каждому импульсу.
Постоянный делитель 2 пропускает кадры и после перехода. Укороченная
последовательность не удерживала режим при изменении яркости. Теперь драйвер
сверяет оба периода при переключении и повторно выводит их перед выходом.
При неподтверждённом переходе он пытается вернуть исходную частоту.

### Переключение частоты во время работы

**Автоматический выбор частоты экрана пока не реализован.** Выбранный при
загрузке режим сохраняется до явного запроса через `hw.backlight.panel_hz`.
В профиле `pong_8` параметр `cpu_gov=1` управляет только частотами CPU.
Тест `--display-test` меняет режимы по заранее заданной последовательности.

Передайте `fb_scan=1 backlight=2` и один из параметров начального режима
`panel_hz=60`, `panel_hz=90` или `panel_hz=120`.
После подтверждения начального режима доступны команды в оболочке XNU.
Для записи нужны права root.

```sh
sysctl hw.backlight.panel_hz
sysctl hw.backlight.panel_hz=60
sysctl hw.backlight.panel_hz=90
sysctl hw.backlight.panel_hz=120
```

Чтение возвращает последний подтверждённый номинал. Ноль означает, что режим
не подтверждён и запись отключена. Повторный запрос текущей частоты не шлёт
команд. При сбое перехода драйвер пытается вернуть предыдущий режим. При
выходе из XNU он возвращает режим, с которым загрузчик передал панель.

Для автоматической проверки задайте переменные из раздела [XNU на телефоне](#xnu-на-телефоне)
и загрузите свежий USB-загрузчик. Следующие команды выполняются на компьютере.

```sh
python3 hakios-pong/ramdisk.py --display-test
export BENCH_RAMDISK="$(realpath hakios-pong/build/display-test.img)"
BENCH_BOARD=pong BENCH_DEFCONFIG=phone_first BENCH_SECS=31 BENCH_FOLLOW=3 \
    BENCH_CMDLINE="rd=md0 fb_scan=1 backlight=2 bl_level=480 panel_hz=120" \
    hakios-xnu-kernel/bench run
grep -E 'panel:|panel scan:|display-test:' hakios-xnu-kernel/logs/last.log
```

Для второго профиля замените `phone_first` на `"$PWD/hakios-pong/configs/pong_8_defconfig"`
и укажите `panel_hz=90` или `panel_hz=60`. Отдельный образ [display-test](display-test.c) выполняет
все шесть направлений с изменением яркости 320 ↔ 480 и запускает оболочку.
Признак успеха — `display-test: six changes OK`. Строка `skipped` означает, что
тест не состоялся. Обычный RAM-диск и режим `--cpu-test` не меняют частоту дисплея.

Проверьте также шесть пар INTF / TE, семь замеров `panel scan` с учётом
старта и возврат загрузчику. Если начальный режим XNU совпадает с режимом
загрузчика, после цикла дополнительные команды не нужны.

### Проверка трёх режимов на A065

В `cape-sde-display-common.dtsi` у всех трёх режимов указана одна частота
линии 897 МГц. Для 90 Гц в Android предусмотрен отдельный набор параметров
PHY. На проверенном устройстве достаточно пяти команд `timing-switch-command`
из `timing@1` при сохранении конфигурации PHY и PLL загрузчика. В этом режиме
панель задаёт TE сама. Пакеты, частота и обе таблицы PHY сверяются с активным
деревом Android при `check.py --dtb`. На другой прошивке сверку нужно повторить.

Итоговая сборка `b7ac23f8` с пакетом `88c20b2` и тестом `0322a31`.
Каждый запуск длился 31 секунду, с `gpu=0` и тестовой оболочкой.

| Локальный лог | Профиль | Режимы XNU, Гц | Калибровка MiniIOMobileFramebuffer, мкс |
| --- | --- | --- | --- |
| `033434-run.log` | `pong_8` | 90 → 120 → 60 → 90 → 60 → 120 → 90 | 11531 → 8644 → 17296 → 11527 → 17300 → 8645 → 11529 |
| `033517-run.log` | `phone_first` | 120 → 60 → 90 → 120 → 90 → 60 → 120 | 8646 → 17297 → 11531 → 8644 → 11529 → 17285 → 8634 |
| `033606-run.log` | `pong_8` | 60 → 90 → 120 → 60 → 120 → 90 → 60 | 17293 → 11530 → 8646 → 17294 → 8644 → 11526 → 17292 |

Все 18 переходов подтверждены INTF и TE. При номинале 90 Гц периоды
по TE после переключений составили 11530–11535 мкс, около 86,7 Гц по
таймеру XNU. Запись через sysctl вместе с проверкой и калибровкой заняла
388–401 мс для 60 Гц, 184–196 мс для 90 Гц и 143–163 мс для 120 Гц.
Яркость достигала 320 и 480, переданные значения DCS равны 343 и 823.
Во всех трёх запусках ядро вернулось без паники, загрузчик получил 120 Гц
и яркость 1024. При первом запуске понадобился повторный начальный замер TE.
Эти тесты не измеряют FPS приложений, мерцание или длительность видимого
перехода. Частоту запрашивает программа через sysctl, автоматической политики нет.

В промежуточном `020820-run.log` не подтвердился возврат к 120 Гц после
шести успешных переключений. Первая команда не прошла, точная причина
не установлена. С `87204018` драйвер повторно проверяет занятость DSI
через 50 мкс и ждёт в пределах исходных 20 мс, если началась передача кадра.
В `020952-run.log` возврат прошёл, но одна калибровка дала 15371 мкс при
INTF / TE 11546 / 11536 мкс. С `b7ac23f8` кадровый буфер проверяет период
относительно подтверждённого режима. При отклонении более 5% он повторяет
замер один раз, затем отключает синхронизацию по недостоверному счётчику.

### Ранние проверки двух режимов на ядре `f8278c4d`

| Локальный лог A065 | Профиль | Режимы XNU, Гц | Периоды после калибровки, мкс |
| --- | --- | --- | --- |
| `020223-run.log` | `pong_8` | 60 → 120 → 60 → 120 → 60 | 17300 → 8646 → 17295 → 8648 → 17299 |
| `020301-run.log` | `phone_first` | 120 → 60 → 120 → 60 → 120 | 8648 → 17305 → 8647 → 17304 → 8647 |

Все восемь переходов подтверждены INTF и TE. Вызов sysctl с измерением
и повторной калибровкой занимал 383–394 мс при переходе на 60 Гц и 146–158 мс
при переходе на 120 Гц. Длительность видимого перехода не измерялась.
В обоих случаях загрузчик получил 120 Гц, яркость 1024. Паники и ошибок DSI
в логах нет. Проверялись ручные запросы из тестовой системы с `gpu=0`.
Автоматический выбор частоты по нагрузке, SpringBoard и режим 90 Гц в тест не входят.

В промежуточном запуске `020049-run.log` начальный замер дал 8648 мкс по INTF
и 10382 мкс по TE. Драйвер оставил исходный режим, тест пропустил переключения.
Пять интервалов TE заняли шесть кадров INTF, что согласуется с пропуском одного
импульса при опросе GPIO. С `834ca2f0` в этом случае драйвер один раз измеряет
TE заново с прежним допуском 5%. Пропуск импульса воспроизведён в модели
драйвера. В двух итоговых запусках на телефоне повторная выборка не потребовалась.
