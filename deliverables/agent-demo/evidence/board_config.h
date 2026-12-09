/*
 * 由板跃开发板Agent 自动生成，请勿手改。
 * 来源设计模型: BREATH-MB v0.1
 */
#pragma once

#define BANYUE_BOARD_NAME "BREATH-MB"
#define BANYUE_BOARD_VERSION "0.1"
#define BANYUE_MCU "ESP32-C3-MINI-1"

/* 引脚映射：信号 -> GPIO */
#define BANYUE_PIN_I2C_SDA 4  /* I2C */
#define BANYUE_PIN_I2C_SCL 5  /* I2C */
#define BANYUE_PIN_BREATH_ADC 0  /* ADC */
#define BANYUE_PIN_MOTOR_DRIVE 6  /* PWM */
#define BANYUE_PIN_MODE_KEY 7  /* GPIO */
#define BANYUE_PIN_STATUS_LED 10  /* GPIO */
#define BANYUE_PIN_PAIR_KEY 3  /* GPIO */

#define BANYUE_PIN_COUNT 7

/* 冻结约束：增量改版不得改变 */
/* board_size_mm = [45, 35] */
/* corner_radius_mm = 3 */
/* mounting_holes = 4 */
/* usb_c = "J1 位于板左侧，TYPE-C-31-M-12，仅供电，数据脚 NC" */
/* battery_connector = "JST-PH2.0，板背面" */
/* imu_orientation = "器件轴向与板边平行" */
/* antenna_keepout_mm = 15 */
/* motor_imu_min_mm = 10 */
/* power_tree = "USB-C 5V -> TP4056 -> DW01A/FS8205A -> ME6211 -> 3V3" */
/* drc_allowlist = ["Slot Region to Track", "Hole to Hole"] */
