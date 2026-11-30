/**
 * SEO, Meta Tags & Canonical Tag Utilities for Royal Libas.
 * 
 * Manages route-specific <title>, <meta name="description">, and <link rel="canonical"> tags dynamically.
 * Prevents a single homepage canonical or description from being falsely broadcasted across the React SPA,
 * while ensuring that returning to the homepage restores the exact brand title and description.
 */

export const CANONICAL_BASE = 'https://royallibasbytanya.com';

export const DEFAULT_HOMEPAGE_TITLE = 'Royal Libas by Tanya | Designer Ethnic Wear in Jhansi';
export const DEFAULT_HOMEPAGE_DESCRIPTION =
  'Explore designer suit sets, co-ord sets and festive wear at Royal Libas by Tanya, Jhansi. Discover styles for everyday moments and special occasions.';

/**
 * Route-specific metadata mapping for all public storefront routes.
 * Guarantees every route has its own title and description and prevents
 * metadata inheritance from previously visited pages.
 */
export const ROUTE_METADATA: Record<string, { title: string; description: string }> = {
  '/': {
    title: DEFAULT_HOMEPAGE_TITLE,
    description: DEFAULT_HOMEPAGE_DESCRIPTION,
  },
  '/shop': {
    title: 'Shop Handcrafted Festive Silhouettes | Royal Libas by Tanya',
    description:
      'Browse our handcrafted collection of designer suit sets, co-ords, and festive silhouettes at Royal Libas by Tanya, Jhansi.',
  },
  '/about': {
    title: 'About Us & Tanya’s Story | Royal Libas',
    description:
      'Learn about Royal Libas by Tanya, our artisanal craftsmanship, and our collection of handcrafted Indian ethnic wear.',
  },
  '/contact': {
    title: 'Contact & Concierge | Royal Libas by Tanya',
    description:
      'Contact Royal Libas by Tanya. Reach out for styling assistance, order inquiries, boutique visit details in Jhansi, or customer support.',
  },
  '/shipping-policy': {
    title: 'Shipping & Delivery Policy | Royal Libas by Tanya',
    description:
      'Learn about Royal Libas shipping timelines, pan-India courier delivery, tamper-proof packaging, and order dispatch terms.',
  },
  '/return-policy': {
    title: 'Returns & Exchange Policy | Royal Libas',
    description:
      'Review the Royal Libas policy regarding all-sales-final terms, size guidance, transit damages, and order cancellation guidelines.',
  },
  '/exchange-policy': {
    title: 'Returns & Exchange Policy | Royal Libas',
    description:
      'Review the Royal Libas policy regarding all-sales-final terms, size guidance, transit damages, and order cancellation guidelines.',
  },
  '/privacy-policy': {
    title: 'Privacy Policy | Royal Libas by Tanya',
    description:
      'Read the privacy policy of Royal Libas by Tanya detailing our data protection standards, payment security, and customer privacy commitments.',
  },
  '/terms-of-service': {
    title: 'Terms of Service | Royal Libas by Tanya',
    description:
      'Read the terms of service and conditions for purchasing handcrafted designer ethnic wear from Royal Libas by Tanya.',
  },
  '/track-order': {
    title: 'Track Your Order | Royal Libas by Tanya',
    description:
      'Track your Royal Libas order status in real time using your order code and registered phone number.',
  },
  '/cart': {
    title: 'Shopping Bag | Royal Libas by Tanya',
    description:
      'Review items in your Royal Libas shopping bag, check quantities, and proceed to checkout.',
  },
  '/checkout': {
    title: 'Secure Guest Checkout | Royal Libas by Tanya',
    description:
      'Complete your order with secure guest checkout, delivery details, and payment options at Royal Libas by Tanya.',
  },
};

/**
 * Dynamically sets or updates the <link rel="canonical"> element in document.head.
 * Accepts either a full URL or a relative path (e.g. '/shop', '/product/gulnaar-set').
 */
export function setCanonicalUrl(urlOrPath: string): void {
  if (typeof document === 'undefined') return;

  let href = urlOrPath.trim();
  if (!href.startsWith('http://') && !href.startsWith('https://')) {
    const cleanPath = href.startsWith('/') ? href : `/${href}`;
    href = cleanPath === '/' ? `${CANONICAL_BASE}/` : `${CANONICAL_BASE}${cleanPath.replace(/\/+$/, '')}`;
  }

  let link = document.querySelector('link[rel="canonical"]') as HTMLLinkElement | null;
  if (!link) {
    link = document.createElement('link');
    link.setAttribute('rel', 'canonical');
    document.head.appendChild(link);
  }
  link.setAttribute('href', href);

  let ogUrl = document.querySelector('meta[property="og:url"]') as HTMLMetaElement | null;
  if (!ogUrl) {
    ogUrl = document.createElement('meta');
    ogUrl.setAttribute('property', 'og:url');
    document.head.appendChild(ogUrl);
  }
  ogUrl.setAttribute('content', href);
}

/**
 * Dynamically sets or updates document.title and synchronizes og:title and twitter:title.
 */
export function setPageTitle(title: string): void {
  if (typeof document === 'undefined') return;

  const content = title.trim();
  document.title = content;

  let ogTitle = document.querySelector('meta[property="og:title"]') as HTMLMetaElement | null;
  if (!ogTitle) {
    ogTitle = document.createElement('meta');
    ogTitle.setAttribute('property', 'og:title');
    document.head.appendChild(ogTitle);
  }
  ogTitle.setAttribute('content', content);

  let twitterTitle = document.querySelector('meta[name="twitter:title"]') as HTMLMetaElement | null;
  if (!twitterTitle) {
    twitterTitle = document.createElement('meta');
    twitterTitle.setAttribute('name', 'twitter:title');
    document.head.appendChild(twitterTitle);
  }
  twitterTitle.setAttribute('content', content);
}

/**
 * Dynamically sets or updates the <meta name="description"> tag in document.head.
 * Also synchronizes og:description and twitter:description when present.
 */
export function setMetaDescription(description: string): void {
  if (typeof document === 'undefined') return;

  const content = description.trim();
  let meta = document.querySelector('meta[name="description"]') as HTMLMetaElement | null;
  if (!meta) {
    meta = document.createElement('meta');
    meta.setAttribute('name', 'description');
    document.head.appendChild(meta);
  }
  meta.setAttribute('content', content);

  let ogDesc = document.querySelector('meta[property="og:description"]') as HTMLMetaElement | null;
  if (!ogDesc) {
    ogDesc = document.createElement('meta');
    ogDesc.setAttribute('property', 'og:description');
    document.head.appendChild(ogDesc);
  }
  ogDesc.setAttribute('content', content);

  let twitterDesc = document.querySelector('meta[name="twitter:description"]') as HTMLMetaElement | null;
  if (!twitterDesc) {
    twitterDesc = document.createElement('meta');
    twitterDesc.setAttribute('name', 'twitter:description');
    document.head.appendChild(twitterDesc);
  }
  twitterDesc.setAttribute('content', content);
}

const PRODUCT_JSONLD_ID = 'rl-product-jsonld';

export interface ProductSeoInput {
  name: string;
  slug: string;
  description?: string | null;
  category?: string | null;
  fabric?: string | null;
  primary_image?: string | null;
  images?: Array<{ url?: string | null; resource_type?: string | null }>;
  variants?: Array<{
    sku?: string | null;
    selling_price?: string | number | null;
    stock?: number | null;
    is_active?: boolean | null;
  }>;
  min_price?: string | number | null;
  total_stock?: number | null;
}

/**
 * Injects or updates Schema.org Product + Offer JSON-LD for Google Rich Snippets and AI search.
 */
export function setProductStructuredData(product: ProductSeoInput, effectiveDescription: string): void {
  if (typeof document === 'undefined') return;

  const productUrl = `${CANONICAL_BASE}/product/${product.slug}`;
  const imageUrls: string[] = [];
  if (product.primary_image) {
    imageUrls.push(product.primary_image);
  }
  if (product.images) {
    for (const img of product.images) {
      if (img.url && (!img.resource_type || img.resource_type === 'image') && !imageUrls.includes(img.url)) {
        imageUrls.push(img.url);
      }
    }
  }

  const activeVariants = (product.variants || []).filter((v) => v.is_active !== false);
  const prices = activeVariants
    .map((v) => Number(v.selling_price))
    .filter((p) => Number.isFinite(p) && p > 0);
  const fallbackMin = Number(product.min_price);
  const offerPrice = prices.length > 0 ? Math.min(...prices) : (Number.isFinite(fallbackMin) && fallbackMin > 0 ? fallbackMin : null);

  const hasStock = activeVariants.some((v) => (v.stock ?? 0) > 0) || (product.total_stock ?? 0) > 0;
  const firstSku = activeVariants.find((v) => v.sku)?.sku;

  const schema: Record<string, any> = {
    '@context': 'https://schema.org',
    '@type': 'Product',
    name: product.name,
    description: effectiveDescription,
    url: productUrl,
    brand: {
      '@type': 'Brand',
      name: 'Royal Libas by Tanya',
    },
  };

  if (imageUrls.length > 0) {
    schema.image = imageUrls;
  }
  if (product.category) {
    schema.category = product.category;
  }
  if (product.fabric) {
    schema.material = product.fabric;
  }
  if (firstSku) {
    schema.sku = firstSku;
  }
  if (offerPrice !== null) {
    schema.offers = {
      '@type': 'Offer',
      url: productUrl,
      priceCurrency: 'INR',
      price: offerPrice.toFixed(2),
      availability: hasStock ? 'https://schema.org/InStock' : 'https://schema.org/OutOfStock',
      itemCondition: 'https://schema.org/NewCondition',
    };
  }

  let scriptEl = document.getElementById(PRODUCT_JSONLD_ID) as HTMLScriptElement | null;
  if (!scriptEl) {
    scriptEl = document.createElement('script');
    scriptEl.id = PRODUCT_JSONLD_ID;
    scriptEl.type = 'application/ld+json';
    document.head.appendChild(scriptEl);
  }
  scriptEl.textContent = JSON.stringify(schema);
}

/**
 * Removes Product JSON-LD when navigating away from a product detail page.
 */
export function clearProductStructuredData(): void {
  if (typeof document === 'undefined') return;
  const existing = document.getElementById(PRODUCT_JSONLD_ID);
  if (existing && existing.parentNode) {
    existing.parentNode.removeChild(existing);
  }
}
