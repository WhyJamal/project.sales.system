from django.db import models
from django.core.validators import MaxValueValidator, MinValueValidator


class Product(models.Model):
    name = models.CharField(max_length=255, blank=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    icon = models.ImageField(upload_to='images/', blank=True, null=True)
    is_active = models.BooleanField(default=True)
    # Display order on the site: smaller comes first. Use 10, 20, 30... so a product can be slipped in between.
    display_order = models.PositiveIntegerField(
        default=1000, db_index=True,
        help_text="Display order on the site: smaller comes first. Use 10, 20, 30... so a product can be slipped in between.",
    )

    badge = models.CharField(max_length=50, blank=True, null=True)
    tags = models.JSONField(blank=True, null=True)  

    hero_section = models.JSONField(blank=True, null=True)
    hero_section_image = models.ImageField(upload_to='images/', blank=True, null=True)
    features_section = models.JSONField(blank=True, null=True)
    features_section_videoID = models.CharField(max_length=50, blank=True, null=True)
    modules_section = models.JSONField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    demo_url = models.URLField(unique=True, blank=True, null=True)

    included_users = models.PositiveIntegerField(
        default=1,
        help_text="Tarif narxiga standart kiritilgan foydalanuvchilar soni (default: 1 ta)"
    )
    extra_user_price = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Limitdan (included_users) tashqari har bir qo'shimcha foydalanuvchi uchun oylik narx"
    )

    class Meta:
        ordering = ['display_order', 'id']

    def __str__(self):
        return self.title


class SoftwareVersion(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="versions"
    )
    
    name = models.CharField(
        max_length=150,
        verbose_name="Software Name"
    )

    version = models.CharField(
        max_length=50,
        verbose_name="Version"
    )

    install_path = models.CharField(
        max_length=500,
        verbose_name="Installation Path"
    )

    description = models.TextField(
        blank=True,
        null=True,
        verbose_name="Description"
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="Is Active"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("name", "version")
        verbose_name = "Software Version"
        verbose_name_plural = "Software Versions"

    def __str__(self):
        return f"{self.name} {self.version}"        
    
class SoftwareVersionMedia(models.Model):
    IMAGE = "image"
    VIDEO = "video"
    FILE = "file"

    MEDIA_TYPES = [
        (IMAGE, "Image"),
        (VIDEO, "Video"),
        (FILE, "File"),
    ]

    update = models.ForeignKey(
        SoftwareVersion,
        on_delete=models.CASCADE,
        related_name="media"
    )

    media_type = models.CharField(
        max_length=10,
        choices=MEDIA_TYPES
    )

    media = models.FileField(upload_to="updates/")

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.update.name} {self.update.version} ({self.media_type})"    


class ProductReview(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="reviews"
    )
    user = models.ForeignKey(
        "users.CustomUser",
        on_delete=models.CASCADE,
        related_name="product_reviews"
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("product", "user")
        verbose_name = "Отзыв"
        verbose_name_plural = "Отзывы"

    def __str__(self):
        return f"{self.product.title} — {self.user} ({self.rating}★)"
