const CUISINE_IMAGE_MAP: Record<string, string> = {
  "south indian": "/images/south-indian.jpg",
  biryani: "/images/biryani.jpg",
  "north indian": "/images/north-indian.jpg",
  chinese: "/images/chinese.jpg",
  desserts: "/images/desserts.jpg",
  healthy: "/images/healthy.jpg",
  seafood: "/images/seafood.jpg",
  "street food": "/images/street-food.jpg",
};

export const HERO_IMAGE = "/images/hero-feast.jpg";

export const CATEGORY_CHIPS: ReadonlyArray<{
  label: string;
  query: string;
  cuisine?: string;
  image: string;
}> = [
  { label: "Dosa", query: "dosa", image: "/images/south-indian.jpg" },
  { label: "Paneer", query: "paneer", image: "/images/north-indian.jpg" },
  { label: "Biryani", query: "", cuisine: "Biryani", image: "/images/biryani.jpg" },
  { label: "Chinese", query: "", cuisine: "Chinese", image: "/images/chinese.jpg" },
  { label: "Street Food", query: "", cuisine: "Street Food", image: "/images/street-food.jpg" },
  { label: "Healthy", query: "", cuisine: "Healthy", image: "/images/healthy.jpg" },
  { label: "Seafood", query: "", cuisine: "Seafood", image: "/images/seafood.jpg" },
  { label: "Desserts", query: "", cuisine: "Desserts", image: "/images/desserts.jpg" },
];

export function getFoodImage(name?: string | null, cuisine?: string | null): string {
  const n = (name ?? "").toLowerCase();
  const c = (cuisine ?? "").toLowerCase();

  if (
    n.includes("dosa") ||
    n.includes("idli") ||
    n.includes("upma") ||
    n.includes("vada") ||
    n.includes("uttapam") ||
    n.includes("sambar") ||
    n.includes("chettinad")
  ) {
    return "/images/south-indian.jpg";
  }
  if (n.includes("biryani") || n.includes("pulao") || n.includes("dum")) {
    return "/images/biryani.jpg";
  }
  if (
    n.includes("noodle") ||
    n.includes("fried rice") ||
    n.includes("manchurian") ||
    n.includes("schezwan") ||
    n.includes("kung pao") ||
    n.includes("chilli") ||
    n.includes("momos")
  ) {
    return "/images/chinese.jpg";
  }
  if (
    n.includes("gulab") ||
    n.includes("rasmalai") ||
    n.includes("custard") ||
    n.includes("chikki") ||
    n.includes("halwa") ||
    n.includes("kheer") ||
    n.includes("sweet") ||
    n.includes("ice cream") ||
    n.includes("dessert") ||
    n.includes("brownie") ||
    n.includes("jamun")
  ) {
    return "/images/desserts.jpg";
  }
  if (
    n.includes("salad") ||
    n.includes("sprouts") ||
    n.includes("khichdi") ||
    n.includes("millet") ||
    n.includes("bowl") ||
    n.includes("oats") ||
    n.includes("quinoa")
  ) {
    return "/images/healthy.jpg";
  }
  if (
    n.includes("fish") ||
    n.includes("prawn") ||
    n.includes("crab") ||
    n.includes("coastal") ||
    n.includes("shrimp") ||
    n.includes("seafood")
  ) {
    return "/images/seafood.jpg";
  }
  if (
    n.includes("pav bhaji") ||
    n.includes("vada pav") ||
    n.includes("pani puri") ||
    n.includes("dabeli") ||
    n.includes("chaat") ||
    n.includes("samosa") ||
    n.includes("bhel")
  ) {
    return "/images/street-food.jpg";
  }
  if (
    n.includes("paneer") ||
    n.includes("dal") ||
    n.includes("paratha") ||
    n.includes("bhature") ||
    n.includes("naan") ||
    n.includes("jeera") ||
    n.includes("chole") ||
    n.includes("butter") ||
    n.includes("tikka")
  ) {
    return "/images/north-indian.jpg";
  }

  return CUISINE_IMAGE_MAP[c] ?? HERO_IMAGE;
}
