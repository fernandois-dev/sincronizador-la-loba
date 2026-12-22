# Changelog

## [2025.09.15]
- Se agrega ventana para crear ordenes de compra e inyectarlas a ODOO}

## [2025.09.22]
- Se agrega ventana para enlistar ordenes de compras de odoo
## [2026.12.09]
- Mercado Público → Oportunidades: licitaciones y Compras Ágiles de ferretería en Talca y alrededores (API de ChileCompra, ticket en MP_TICKET). Revisar ahora (F5), detalle con productos pedidos, seguimiento nueva/vista/postular/descartada y contador en el menú.
## [2026.12.10]
- Caja → Cuadre de caja: resumen del día de la planilla "Caja La Loba - Ventas diarias" (pestaña dd-mm-aa): total general, Ferretería, Frenos, cantidad de ventas, Klap por empresa (monto y cantidad, con el cierre de lote anotado), efectivo y transferencias; y total y cantidad de ventas de Odoo con la diferencia. ID de la planilla en `server_settings.cfg [GOOGLE] caja`.
- Cuadre de caja enfocado en la comparación: Planilla de caja y Odoo lado a lado con total y número de ventas, y la diferencia (planilla − Odoo) abajo. El detalle de la planilla (Ferretería, Frenos, efectivo y Klap por empresa) queda plegado en "Ver detalle".
- Cuadre de caja: el detalle de la planilla incluye las transferencias (monto y número de ventas).
- Sistema → Configuración rehecha: todos los parámetros de server_settings.cfg y .env se pueden completar desde la app, ordenados en grupos (Archivos, Odoo, Google, Empresa, Impresora, Mercado Libre, Mercado Público, Asistente IA, Reportes por correo, Sistema) con su estado, una ayuda y el archivo donde se guarda cada uno. Un solo "Guardar cambios" (Ctrl+S) guarda todo lo modificado sin borrar los comentarios de los archivos. Los parámetros se definen en `utilities/parametros.py`.
- Cuadre de caja: botón "Ver diferencias" que cruza venta por venta la planilla con las órdenes de Odoo (por monto): solo en Odoo, solo en la planilla, montos distintos y redondeos, y marca los productos con precio sospechoso (ej. $1). La primera columna de la planilla es el folio de la boleta o factura.
- Cuadre de caja: flechas para ir al día anterior y al siguiente (también Alt+← y Alt+→), y en "Ver diferencias" cada orden de Odoo tiene un botón para ver sus productos (cantidad, precio unitario y total).
- Cuadre de caja: en "Ver diferencias", las órdenes de Odoo creadas otro día (cotizaciones confirmadas después: Odoo les cambia la fecha al confirmarlas) muestran "creada el dd-mm", y al emparejar por monto quedan al final, así que si sobra una de un monto repetido, sobra esa.
- Cuadre de caja: Odoo se lee desde la caja (Punto de Venta), con "Ver detalle" igual al de la planilla: Ferretería y Frenos (según el usuario que creó la cotización), Efectivo, Transferencia, Tarjeta total y Tarjeta por empresa (cada empresa tiene su máquina Klap). La diferencia muestra planilla, Odoo y diferencia por empresa y medio de pago. Los días sin ventas en la caja (antes del 18-12-2026) siguen con el total de las órdenes de venta.
- Cuadre de caja: cierre de la caja de Odoo. Por cada sesión del Punto de Venta cerrada ese día se muestran apertura, efectivo esperado, efectivo contado (cash_register_balance_end_real) y la diferencia; si la caja no se cerró, se avisa. La tabla de diferencias compara el efectivo contado de la planilla con el de Odoo.
- Cuadre de caja: lee el efectivo inicial de la planilla (P7, nuevo en el cuadro CIERRE DE CAJA). La diferencia del efectivo de la planilla es contado − (inicial + efectivo del día), y la tabla compara el efectivo inicial de la planilla con la apertura de la caja de Odoo.
- Caja → Resumen mensual (nuevo): calendario y tabla del mes. Cada día se pinta azul (cuadrado), rojo (diferencia), ámbar (falta un dato) o gris (sin planilla) según dos controles: T planilla vs Odoo (total y desglose) y E efectivo contado = inicial + efectivo del día. Muestra lo vendido (1,3 M), la diferencia más grande (−30 K), los totales del mes y los días cuadrados; clic en un día abre su cuadre, con "Volver al mes". El mes se lee con una consulta a Google y unas pocas a Odoo.
- Configuración → Caja → Tolerancia de cuadre (por defecto $1.000, para redondeos de productos a granel). En la tabla del día, las diferencias dentro de la tolerancia se ven en gris.
- Cuadre de caja, "Ver diferencias": con montos repetidos se empareja la orden con el mismo medio de pago y después la de la misma empresa, así sobra la venta correcta. Sección nueva "Medio de pago distinto" (mismo monto, otro medio). Los días cobrados en la caja se cruzan con las órdenes de la caja (las mismas del total), no con las órdenes de venta.
