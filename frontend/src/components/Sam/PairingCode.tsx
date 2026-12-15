import { useEffect, useState } from 'react';
import QRCode from 'qrcode';

/** Renders the WhatsApp linked-device QR code (scan: WhatsApp → Verknüpfte Geräte). */
export function PairingCode({ data, size = 200 }: { data: string; size?: number }) {
  const [src, setSrc] = useState('');
  useEffect(() => {
    QRCode.toDataURL(data, { margin: 1, width: size, color: { dark: '#03070d', light: '#dbe7f3' } })
      .then(setSrc)
      .catch(() => setSrc(''));
  }, [data, size]);
  if (!src) return null;
  return <img src={src} width={size} height={size} alt="WhatsApp-Kopplungscode" style={{ borderRadius: 10 }} />;
}
