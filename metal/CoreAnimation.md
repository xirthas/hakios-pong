# Аппаратная композиция CoreAnimation в backboardd

Проверка рассчитана на Darwin 27.2 (24B119) в RAM на Nothing Phone (2)
A065 с 12 ГиБ. Профиль `pong_darwin` отдаёт XNU семь ядер. CPU0 обслуживает
USB. Параметры GPU действуют один запуск.

## Что запускается

`metal_only=backboardd` даёт доступ к Arcturus только оконному серверу.
CoreAnimation использует Metal для композиции слоёв в IOSurface, затем
MiniIOMobileFramebuffer выводит результат. Приложения и сам SpringBoard
по-прежнему могут рисовать содержимое своих слоёв на CPU. Режимы GMEM,
UBWC и прямое сканирование из IOSurface отключены.

Нужны [загрузчик для 12 ГиБ и образы Darwin](../BUILDING.md#darwin-на-a065-с-12-гиб),
[окружение сборки Metal](README.md#сборка) и четыре файла прошивки GPU.
В подготовленном `system27-static.apfs` из iPhone12,1 уже есть
`/System/Library/Frameworks/QuartzCore.framework/default.metallib` (8 682 464 байта)
и ссылка на `/hakios/lib/HakiosMetal.bundle`. Полный System с ключом
`--metal` для этой проверки не требуется.

Из общего каталога репозиториев выполните

```sh
export HAKIOS_DEVICES="$PWD/hakios-pong"
export DARWIN_SDK="$PWD/local/sdks/iPhoneOS16.5.sdk"
export BENCH_KERNEL="$PWD/xnu-12377-hakios/BUILD/obj/mach.development.bcm2837"
make -C hakios-xnu-kernel kernel-check
hakios-pong/metal/build.sh
export BENCH_RAMDISK="$PWD/hakios-pong/build/metal/coreanimation.apfs"
python3 hakios-pong/check.py --darwin ios27/system27-static.apfs \
  "$BENCH_RAMDISK" ios27/DeviceTree.bin
```

[Скрипт](build.sh) собирает два малых диска. В `metal.apfs` запускается
отдельный тестовый клиент. В `coreanimation.apfs` остаётся плагин, отсутствуют
`metal-test` и его `test.metallib`, а `rc.jobs` не запускает других клиентов.
Оконный сервер запускается через системный launchd.

## Запуск

В штатном bootloader выполните

```sh
export BENCH_BOARD=pong BENCH_DEFCONFIG="$HAKIOS_DEVICES/configs/pong_darwin_defconfig"
export BENCH_IDENTITY="$PWD/ios27/identity.bin" BENCH_HOME=fastboot
fastboot boot hakios-pong/build/large-memory/pong-usb.img
sleep 7
fastboot -s xnuloader getvar board
```

После ответа `board: pong` передайте System. Дождитесь сообщения о числе
переданных байт. Затем запустите XNU.

```sh
hakios-xnu-kernel/bench ramdisk "$PWD/ios27/system27-static.apfs"
BENCH_SECS=360 BENCH_FOLLOW=4 BENCH_FOLLOW_KEEP=1 \
  BENCH_CMDLINE="gpu=1 metal=1 metal_only=backboardd metal_fps=1 arcturus_hud=0 poster_collections=1 hv_wdt_log=1 msgbuf=524288" \
  hakios-xnu-kernel/bench run
```

`arcturus_hud=0` скрывает окно прогрева кэша. При первом запуске компилятор
работает с пустым кэшем, на экране может несколько минут оставаться
логотип Apple. `poster_collections=1` выбирает штатные обои Collections,
поскольку расширение MercuryPoster не входит в список клиентов Metal.

После `result: returned` верните телефон в штатный bootloader и проверьте
полный журнал. Ответы fastboot должны быть `taro` и `no`.

```sh
fastboot -s xnuloader reboot bootloader
fastboot getvar product
fastboot getvar is-userspace
python3 hakios-pong/metal/verify_ca.py hakios-xnu-kernel/logs/last.log
```

## Как проверить вывод

[Проверка журнала](verify_ca.py) сопоставляет устройство, графические
конвейеры и замеры GPU для одного PID backboardd. Для как минимум двух
разных заданий она проверяет, что дисплейный драйвер получил IOSurface,
которую Arcturus использовал как цель отрисовки. В конце номера последнего
завершённого и отправленного заданий должны совпасть. Число найденных
совпадений зависит от периодичности журнала и не равно числу кадров.

У CoreAnimation счётчик `presented` в плагине может оставаться нулевым.
Оконный сервер передаёт поверхности через framebuffer swap. Скорость вывода
во время движения видна в строках `fps: ... a second while moving` драйвера
дисплея. Визуальную правильность кадра проверяйте отдельно на телефоне
или снимком через `bench screenshot`.

## Результаты на A065

В первом запуске (`230155-run.log`, 140 с) backboardd открыл Adreno 730v3.
Две тяжёлые программы QuartzCore впервые собрались за 28,2 и 24,0 с.
Снимки показали экран блокировки с часами и окном кэша на чёрном фоне.
Дисплейный драйвер зафиксировал шесть смен поверхностей с разными номерами
заданий GPU. При остановке завершились 524 из 524 заданий, ошибок SMMU и
паники не было.

В повторном запуске (`094920-run.log`, 360 с, команда выше) устройство
получил только `backboardd` с PID 36. После холодного старта экран блокировки
появился примерно на 140-й секунде. На рабочем столе видны цветные обои.
Проверены листание страниц, системное уведомление, Пункт управления,
«Настройки», «Часы» и карточки обоих приложений. Пользователь подтвердил
возврат из «Недавних» без чёрного экрана. На снимках шторки и карточек
видно размытие фона. В журнале есть отрисовка с программами
`glass_background_cr_lph` и `glass_background_sdf_cr_lph`.

- Драйвер дисплея показал связь между целевыми поверхностями и 34 разными
  заданиями GPU в периодических отчётах. Завершились 2271 из 2271 заданий,
  `idle 1 global fault 0 reset 1 detached 6`. XNU вернулся без паники.
- Медиана скорости вывода составила 22,5 кадра/с по 80 интервалам движения
  длительностью от 500 мс. Разброс от 14,9 до 54,2 кадра/с включает разные
  сцены. Это замер конкретного сеанса с диагностикой, частота обновления
  панели измеряется отдельно.
- Виджеты погоды и календаря остались пустыми. Часть значков в «Настройках»
  и «Недавних» показана серыми заглушками. В журнале есть падения
  `mobileactivationd`, `safetyalertsd`, `FinHealthXPCServices` и
  `icloudmailagent`. Связь этих сбоев с графикой не установлена.
  Перезапусков SpringBoard или backboardd и отказов команд Arcturus в
  этом тесте не обнаружено.
