import logging

from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.orders.models import Order
from apps.orders.serializers import (
    OrderCreateSerializer,
    OrderPaymentStatusSerializer,
    OrderSerializer,
    PaymentTransactionSerializer,
)
from apps.orders.services import (
    OrderNotFoundError,
    OrderService,
    OrderValidationError,
)
from apps.orders.tokens import validate_order_token
from apps.payments.providers import PaymentProviderError

logger = logging.getLogger(__name__)


def _get_order_for_request(request, order_number: str) -> Order:
    """Obtiene el pedido y exige el token firmado que se entrega al crearlo."""
    order = get_object_or_404(Order, order_number=order_number)
    token = (
        request.headers.get("X-Order-Token")
        or request.query_params.get("token")
        or ""
    )
    if not validate_order_token(token, order):
        raise PermissionDenied("Token de pedido inválido o expirado.")
    return order


class OrderViewSet(viewsets.GenericViewSet):
    # Checkout público: no usar SessionAuthentication aquí. Si el navegador
    # tiene una sesión de admin iniciada, DRF aplicaría la validación CSRF a
    # estos POST y rompería la creación del pedido para el propio personal.
    authentication_classes = []
    permission_classes = [AllowAny]
    queryset = Order.objects.all()
    lookup_field = "order_number"

    def get_serializer_class(self):
        if self.action == "create_order":
            return OrderCreateSerializer
        if self.action == "payment_status":
            return OrderPaymentStatusSerializer
        if self.action == "create_nequi_qr":
            return PaymentTransactionSerializer
        return OrderSerializer

    @action(detail=False, methods=["post"], url_path="orders")
    def create_order(self, request):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            order = OrderService.create_order(
                items=data["items"],
                customer_name=data.get("customer_name", ""),
                customer_email=data.get("customer_email", ""),
                customer_phone=data.get("customer_phone", ""),
                idempotency_key=data.get("idempotency_key", ""),
            )
        except OrderValidationError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            OrderSerializer(order).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["get"], url_path="payment/status")
    def payment_status(self, request, order_number=None):
        order = _get_order_for_request(request, order_number)
        try:
            txn = OrderService.check_payment_status(order)
        except OrderNotFoundError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)

        return Response(
            OrderPaymentStatusSerializer({
                "order_status": order.status,
                "payment_status": txn.status,
                "order_number": order.order_number,
                "qr_code": txn.qr_code or "",
                "qr_payload": txn.qr_payload or "",
                "expires_at": txn.expires_at,
                "paid_at": txn.paid_at,
            }).data
        )

    @action(detail=True, methods=["post"], url_path="payment/nequi")
    def create_nequi_qr(self, request, order_number=None):
        order = _get_order_for_request(request, order_number)
        try:
            txn = OrderService.create_payment(order)
        except OrderValidationError as exc:
            return Response(
                {"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        except PaymentProviderError as exc:
            # El detalle del proveedor puede incluir datos internos: se registra
            # en el servidor y al cliente solo se le devuelve un mensaje genérico.
            logger.warning(
                "Error del proveedor de pago order=%s code=%s",
                order.order_number,
                exc.code,
                exc_info=True,
            )
            return Response(
                {"error": "No fue posible generar el pago con Nequi.", "code": exc.code},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(
            PaymentTransactionSerializer(txn).data,
            status=status.HTTP_201_CREATED,
        )